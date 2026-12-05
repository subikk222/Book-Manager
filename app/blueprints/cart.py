from flask import Blueprint, flash, jsonify, redirect, render_template, request, session, url_for
from datetime import datetime, timedelta, timezone
from sqlalchemy import func

from app.decorators import login_required
from app.extensions import db
from app.models import Book, BookQuantity, Borrowing, CartItem, User

bp = Blueprint("cart", __name__)

BORROW_MINUTES = 1


def get_borrowing_deadline(borrowing):
    borrowed_at = borrowing.borrowed_at
    if borrowed_at.tzinfo is None:
        borrowed_at = borrowed_at.replace(tzinfo=timezone.utc)
    return borrowed_at + timedelta(minutes=BORROW_MINUTES)


def has_overdue_books(user_id):
    borrowings = Borrowing.query.filter(
        Borrowing.user_id == user_id,
        Borrowing.returned_quantity < Borrowing.quantity
    ).all()
    now = datetime.now(timezone.utc)
    for borrowing in borrowings:
        if get_borrowing_deadline(borrowing) < now:
            return True
    return False


@bp.route("/api/borrow", methods=["POST"])
def api_borrow():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    title = (data.get("title") or "").strip()
    try:
        quantity = int(data.get("quantity", 1))
        if quantity < 1:
            raise ValueError
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "invalid_quantity"}), 400

    if not username or not title:
        return jsonify({"ok": False, "error": "username_and_title_required"}), 400

    user = User.query.filter_by(username=username).first()
    if not user:
        return jsonify({"ok": False, "error": "user_not_found"}), 404

    if has_overdue_books(user.id):
        return jsonify({"ok": False, "error": "overdue_books"}), 400

    book = Book.query.filter(func.lower(Book.title) == title.lower()).first()
    if not book:
        return jsonify({"ok": False, "error": "book_not_found"}), 404

    stock = BookQuantity.query.filter_by(book_id=book.id).first()
    if not stock or stock.quantity < quantity:
        available = stock.quantity if stock else 0
        return jsonify(
            {"ok": False, "error": "not_enough_stock", "available": available}
        ), 400

    borrowing = Borrowing(
        user_id=user.id,
        book_id=book.id,
        quantity=quantity,
    )
    stock.quantity -= quantity
    db.session.add(borrowing)
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    deadline = get_borrowing_deadline(borrowing)
    return jsonify(
        {
            "ok": True,
            "message": (
                f"Borrowed «{book.title}» × {quantity} for {username}. "
                f"Return within {BORROW_MINUTES} minutes "
                f"(deadline UTC {deadline.strftime('%H:%M:%S')})."
            ),
            "borrowing": {
                "id": borrowing.id,
                "username": username,
                "title": book.title,
                "quantity": quantity,
                "deadline_ts": int(deadline.timestamp()),
            },
        }
    )


@bp.route("/api/borrowings/due")
def api_borrowings_due():
    try:
        within = int(request.args.get("within_seconds", 120))
    except (TypeError, ValueError):
        within = 120
    within = max(0, min(within, 3600))

    now = datetime.now(timezone.utc)
    horizon = now + timedelta(seconds=within)

    rows = (
        db.session.query(Borrowing, User, Book)
        .join(User, User.id == Borrowing.user_id)
        .join(Book, Book.id == Borrowing.book_id)
        .filter(Borrowing.returned_quantity < Borrowing.quantity)
        .all()
    )

    items = []
    for borrowing, user, book in rows:
        deadline = get_borrowing_deadline(borrowing)
        if deadline > horizon:
            continue
        remaining = borrowing.quantity - borrowing.returned_quantity
        seconds_left = int((deadline - now).total_seconds())
        items.append(
            {
                "borrowing_id": borrowing.id,
                "username": user.username,
                "title": book.title,
                "remaining": remaining,
                "deadline_ts": int(deadline.timestamp()),
                "seconds_left": seconds_left,
                "overdue": seconds_left < 0,
            }
        )

    return jsonify({"ok": True, "borrowings": items})


@bp.route("/api/return", methods=["POST"])
def api_return():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    title = (data.get("title") or "").strip()

    if not username or not title:
        return jsonify({"message": "Username and book title are required."}), 400

    user = User.query.filter_by(username=username).first()
    if not user:
        return jsonify({"message": f"User '{username}' not found."}), 404

    book = Book.query.filter(func.lower(Book.title) == title.lower()).first()
    if not book:
        return jsonify({"message": f"Book '{title}' not found."}), 404

    borrowing = (
        Borrowing.query.filter(
            Borrowing.user_id == user.id,
            Borrowing.book_id == book.id,
            Borrowing.returned_quantity < Borrowing.quantity,
        )
        .order_by(Borrowing.id.asc())
        .first()
    )
    if not borrowing:
        return jsonify(
            {"message": f"{username} has no outstanding copies of '{book.title}'"}
        ), 400

    stock = BookQuantity.query.filter_by(book_id=book.id).first()
    if not stock:
        stock = BookQuantity(book_id=book.id, quantity=0)
        db.session.add(stock)

    borrowing.returned_quantity += 1
    stock.quantity += 1
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    return jsonify(
        {
            "message": (
                f"{username} successfully returned '{book.title}'\n"
                f"Available copies: {stock.quantity}"
            )
        }
    ), 200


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
    flash("Book returned successfully!", "success")
    return redirect(url_for("cart.my_borrowings"))
