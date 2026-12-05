from idlelib.debugobj_r import remote_object_tree_item

from flask import Blueprint, flash, redirect, render_template, request, session, url_for, jsonify
from datetime import datetime, timedelta, timezone
import os

from app.decorators import login_required
from app.extensions import db
from app.models import Book, BookQuantity, Borrowing, CartItem, User

bp = Blueprint("cart", __name__)


def get_borrowing_deadline(borrowing):
    borrowed_at = borrowing.borrowed_at
    if borrowed_at.tzinfo is None:
        borrowed_at = borrowed_at.replace(tzinfo=timezone.utc)
    return borrowed_at + timedelta(minutes=1)
def has_overdue_books(user_id):
    borrowings = Borrowing.query.filter(
        Borrowing.user_id == user_id,
        Borrowing.returned_quantity < Borrowing.quantity
    ).all()
    now = datetime.now(timezone.utc)
    for borrowing in borrowings:
        if get_borrowing_deadline(borrowing) >= now:
            return True
    return False


@bp.route("/cart")
@login_required
def view_cart():
    items = (
        db.session.query(
            CartItem.id,
            CartItem.book_id,
            CartItem.quantity,
            Book.title,
            Book.image,
            BookQuantity.quantity.label("stock"),
        )
        .join(Book, Book.id == CartItem.book_id)
        .join(BookQuantity, BookQuantity.book_id == Book.id)
        .filter(CartItem.user_id == session["user_id"])
        .all()
    )
    return render_template("cart.html", items=items)


@bp.route("/cart/remove/<int:cart_id>", methods=["POST"])
@login_required
def remove_from_cart(cart_id):
    item = CartItem.query.filter_by(id=cart_id, user_id=session["user_id"]).first()
    if item:
        db.session.delete(item)
        db.session.commit()
        flash("Book removed from cart.", "success")
    return redirect(url_for("cart.view_cart"))


@bp.route("/cart/add/<int:book_id>", methods=["POST"])
@login_required
def add_to_cart(book_id):
    try:
        quantity = int(request.form.get("quantity", 1))
        if quantity < 1:
            raise ValueError
    except (ValueError, TypeError):
        flash("Invalid quantity.", "error")
        return redirect(url_for("books.index"))

    stock_row = BookQuantity.query.filter_by(book_id=book_id).first()
    if not stock_row:
        flash("Book not found.", "error")
        return redirect(url_for("books.index"))

    existing = CartItem.query.filter_by(
        user_id=session["user_id"], book_id=book_id
    ).first()
    current = existing.quantity if existing else 0

    if current + quantity > stock_row.quantity:
        flash(f"Not enough stock. Available: {stock_row.quantity}.", "error")
    else:
        if existing:
            existing.quantity = current + quantity
        else:
            db.session.add(
                CartItem(
                    user_id=session["user_id"],
                    book_id=book_id,
                    quantity=quantity,
                )
            )
        db.session.commit()
        flash("Book added to cart successfully.", "success")

    return redirect(url_for("books.index"))


@bp.route("/checkout", methods=["POST"])
@login_required
def checkout():
    user_id = session["user_id"]

    if has_overdue_books(user_id):
        flash("You have overdue.", "error")
        return redirect(url_for("cart.my_borrowings"))

    items = (
        db.session.query(CartItem, BookQuantity)
        .join(BookQuantity, BookQuantity.book_id == CartItem.book_id)
        .filter(CartItem.user_id == user_id)
        .all()
    )

    if not items:
        flash("Your cart is empty.", "error")
        return redirect(url_for("cart.view_cart"))

    if any(cart_item.quantity > stock.quantity for cart_item, stock in items):
        flash("Not enough books in stock.", "error")
        return redirect(url_for("cart.view_cart"))

    try:
        for cart_item, stock in items:
            db.session.add(
                Borrowing(
                    user_id=user_id,
                    book_id=cart_item.book_id,
                    quantity=cart_item.quantity,
                )
            )
            stock.quantity -= cart_item.quantity
            db.session.delete(cart_item)
        db.session.commit()
        flash("Books borrowed successfully!", "success")
    except Exception:
        db.session.rollback()
        raise

    return redirect(url_for("cart.my_borrowings"))


@bp.route("/my_borrowings")
@login_required
def my_borrowings():
    borrowings = (
        Borrowing.query.filter_by(user_id=session["user_id"])
        .order_by(Borrowing.id.desc())
        .all()
    )
    for borrowing in borrowings:
        borrowing.deadline_timestamp = int(get_borrowing_deadline(borrowing).timestamp())
    return render_template("my_borrowings.html", borrowings=borrowings)

@bp.route("/my_borrowings/<int:borrowing_id>", methods=["POST"])
@login_required
def return_book(borrowing_id):
    borrowing = Borrowing.query.filter_by(
        id=borrowing_id, user_id=session["user_id"]
    ).first()

    if not borrowing:
        flash("Book not found.", "error")
        return redirect(url_for("cart.my_borrowings"))

    remaining = borrowing.quantity - borrowing.returned_quantity
    try:
        quantity = int(request.form.get("quantity", 0))
    except (ValueError, TypeError):
        quantity = 0

    if quantity < 0 or quantity > remaining:
        flash("Invalid quantity.", "error")
        return redirect(url_for("cart.my_borrowings"))

    stock = BookQuantity.query.filter_by(book_id=borrowing.book_id).first()

    if not stock:
        stock = BookQuantity(
            book_id=borrowing.book_id,
            quantity=0
        )
        db.session.add(stock)

    borrowing.returned_quantity += quantity
    stock.quantity += quantity

    db.session.commit()
    flash("Book borrowed successfully!", "success")
    return redirect(url_for("cart.my_borrowings"))

@bp.route("/api/return", methods=["POST"])
def api_return():
    data = request.get_json() or {}

    username = data.get("username", "").strip()
    title = data.get("title", "").strip()

    if not username or not title:
        return jsonify({"message": "Username and book title are required."}), 400

    user = User.query.filter_by(username=username).first()

    if not user:
        return jsonify({"message": f"User '{username}' not found."}), 404

    book = Book.query.filter(
        db.func.lower(Book.title) == title.lower()
    ).first()

    if not book:
        return jsonify({"message": f"Book '{title}' not found."}), 404

    borrowing = Borrowing.query.filter(
        Borrowing.user_id == user.id,
        Borrowing.book_id == book.id,
        Borrowing.returned_quantity < Borrowing.quantity
    ).order_by(Borrowing.id.asc()).first()

    if not borrowing:
        return jsonify({"message": f"{username} has no outstanding copies of '{book.title}"}), 400

    stock = BookQuantity.query.filter_by(book_id=book.id).first()

    if not stock:
        stock = BookQuantity(book_id=book.id, quantity=0)
        db.session.add(stock)

    borrowing.returned_quantity += 1
    stock.quantity += 1

    db.session.commit()

    return jsonify({"message": f"{username} successfully returned '{book.title}'\n" f"Available copies: {stock.quantity}"}), 200