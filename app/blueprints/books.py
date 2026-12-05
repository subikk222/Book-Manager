from flask import Blueprint, flash, redirect, render_template, request, session, url_for, jsonify
from sqlalchemy.orm import joinedload
from sqlalchemy import func, cast, String, or_
from sqlalchemy.exc import IntegrityError

from app.decorators import login_required
from app.extensions import db
from app.models import Book, BookQuantity, CartItem, Review, User, Borrowing

bp = Blueprint("books", __name__)


@bp.route("/api/books", methods=["GET"])
def api_books():
    books = Book.query.order_by(Book.id.asc()).all()

    return jsonify(
        [
            {
                "id": book.id,
                "title": book.title,
                "author": book.author,
                "year": book.year,
                "genre": book.genre,
                "image": book.image,
                "stock": book.stock,
                "price": book.price
            }
            for book in books
        ]
    )


@bp.route("/api/books", methods=["POST"])
def api_add_book():
    data = request.get_json(silent=True) or {}

    try:
        title = str(data.get("title", "")).strip()
        author = str(data.get("author", "")).strip()
        genre = str(data.get("genre", "")).strip()
        image = str(data.get("image", "")).strip()

        year = int(data.get("year", 0))
        price = float(data.get("price", -1))
        quantity = int(data.get("quantity", -1))

        if not title or not author or not genre:
            return jsonify({"ok": False, "error": "Missing book information"}), 400

        if year < 1 or year > 2026:
            return jsonify({"ok": False, "error": "Invalid publication year"}), 400

        if price < 0 or quantity < 0:
            return jsonify({"ok": False, "error": "Invalid price or quantity"}), 400

        if not image.startswith(("http://", "https://")):
            return jsonify({"ok": False, "error": "Invalid image URL"}), 400

        book = Book(
            image=image,
            title=title,
            author=author,
            year=year,
            genre=genre,
            price=price,
        )

        db.session.add(book)
        db.session.flush()



        db.session.add(
            BookQuantity(
                book_id=book.id,
                quantity=quantity
            )
        )

        db.session.commit()

        return jsonify({
            "ok": True,
            "book": {
                "id": book.id,
                "title": book.title,
                "author": book.author,
                "year": book.year,
                "genre": book.genre,
                "price": book.price,
                "image": book.image,
                "stock": book.stock
            }
        }), 201

    except (ValueError, TypeError):
        db.session.rollback()
        return jsonify({"ok": False, "error": "Invalid input values"}), 400

    except Exception:
        db.session.rollback()
        return jsonify({"ok": False, "error": "Database error"}), 500


@bp.route("/")
def index():
    search = request.args.get("search", "")
    fields = request.args.getlist("field")
    sort = request.args.get("sort")

    query = Book.query.outerjoin(BookQuantity)

    allowed = {
        "title": Book.title,
        "author": Book.author,
        "genre": Book.genre,
        "year": Book.year,
        "price": Book.price
    }

    if search:
        selected = fields or ["title"]
        conditions = []

        for field in selected:
            column = allowed.get(field)

            if column is not None:
                conditions.append(cast(column, String).like(f"%{search}%"))

        if conditions:
            query = query.filter(or_(*conditions))

    if sort in ("asc", "desc"):
        query = query.order_by(
            Book.year.asc() if sort == "asc" else Book.year.desc()
        )

    books = query.all()

    popular_books = (
        db.session.query(
            Book.id,
            Book.title,
            Book.image,
            func.round(func.avg(Review.rating), 1).label("average_rating"),
            func.count(Review.id).label("review_count"),
        )
        .join(Review, Review.book_id == Book.id)
        .group_by(Book.id)
        .order_by(func.avg(Review.rating).desc(), func.count(Review.id).desc())
        .limit(5)
        .all()
    )

    return render_template(
        "index.html",
        books=books,
        count=len(books),
        search=search,
        popular_books=popular_books,
    )


@bp.route("/add", methods=["GET", "POST"])
# @login_required
def add():
    if request.method == "POST":
        try:
            year = int(request.form.get("year", ""))
            price = float(request.form.get("price", ""))
            quantity = int(request.form.get("quantity", "10"))

            if year < 1 or year > 2026 or quantity < 0 or price < 0:
                raise ValueError

            title = request.form.get("title", "").strip()
            author = request.form.get("author", "").strip()
            genre = request.form.get("genre", "").strip()
            image = request.form.get("image", "").strip()

            if not title or not author or not genre:
                raise ValueError

            if not image.startswith(("http://", "https://")):
                raise ValueError

            book = Book(
                image=image,
                title=title,
                author=author,
                year=year,
                genre=genre,
                price=price,
            )

            db.session.add(book)
            db.session.flush()

            db.session.add(
                BookQuantity(book_id=book.id, quantity=quantity)
            )

            db.session.commit()

            flash("New book was successfully added.", "success")
            return redirect(url_for("books.index"))

        except (TypeError, ValueError):
            db.session.rollback()
            flash("Invalid year, price, quantity, or book information.", "error")

        except Exception:
            db.session.rollback()
            flash("Database error while adding book.", "error")

    return render_template("add.html")


@bp.route("/edit/<int:id>", methods=["GET", "POST"])
@login_required
def edit(id):
    book = Book.query.get(id)

    if book is None:
        flash("Book not found.", "error")
        return redirect(url_for("books.index"))

    if request.method == "POST":
        try:
            year = int(request.form.get("year", ""))
            price = float(request.form.get("price", ""))
            quantity = int(request.form.get("quantity", ""))

            if year < 1 or year > 2026 or quantity < 0 or price < 0:
                raise ValueError

            title = request.form.get("title", "").strip()
            author = request.form.get("author", "").strip()
            genre = request.form.get("genre", "").strip()
            image = request.form.get("image", "").strip()

            if not title or not author or not genre:
                raise ValueError

            if not image.startswith(("http://", "https://")):
                raise ValueError

            book.image = image
            book.title = title
            book.author = author
            book.year = year
            book.genre = genre
            book.price = price

            if book.quantity_row is None:
                db.session.add(
                    BookQuantity(book_id=book.id, quantity=quantity)
                )
            else:
                book.quantity_row.quantity = quantity

            db.session.commit()

            flash("Book was successfully updated.", "success")
            return redirect(url_for("books.index"))

        except (TypeError, ValueError):
            db.session.rollback()
            flash("Invalid year, price, quantity, or book information.", "error")

        except Exception:
            db.session.rollback()
            flash("Database error while updating book.", "error")

    return render_template("edit.html", book=book)


@bp.route("/delete/<int:id>", methods=["GET", "POST"])
@login_required
def delete(id):
    book = Book.query.get(id)

    if book is None:
        flash("Book not found.", "error")
        return redirect(url_for("books.index"))

    CartItem.query.filter_by(book_id=id).delete()
    Review.query.filter_by(book_id=id).delete()
    BookQuantity.query.filter_by(book_id=id).delete()

    db.session.delete(book)
    db.session.commit()

    flash("Book was successfully deleted.", "success")
    return redirect(url_for("books.index"))


@bp.route("/review/<int:book_id>", methods=["GET", "POST"])
@login_required
def review(book_id):
    book = Book.query.get(book_id)

    if book is None:
        flash("Book not found.", "error")
        return redirect(url_for("books.index"))

    if request.method == "POST":
        rating = request.form.get("rating", type=int)
        comment = request.form.get("comment", "").strip()

        if rating is None or rating < 1 or rating > 5 or not comment:
            flash("Invalid rating.", "error")

        else:
            try:
                db.session.add(
                    Review(
                        user_id=session["user_id"],
                        book_id=book_id,
                        rating=rating,
                        comment=comment,
                    )
                )
                db.session.commit()
                flash("Review submitted.", "success")
                return redirect(url_for("books.index"))
            except IntegrityError:
                db.session.rollback()
                flash("You already reviewed this book.", "error")

    reviews = (
        Review.query.options(joinedload(Review.user))
        .filter_by(book_id=book_id)
        .order_by(Review.id.desc())
        .all()
    )
    return render_template("review.html", book=book, reviews=reviews)




@bp.route("/api/borrow", methods=["POST"])
def api_borrow():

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

    stock = BookQuantity.query.filter_by(book_id=book.id).first()

    if stock is None:
        stock = BookQuantity(book_id=book.id, quantity=10)
        db.session.add(stock)

    if stock.quantity <= 0:
        return jsonify({"message": "This book is out of stock."}), 400

    stock.quantity -= 1

    borrowing = Borrowing(
        user_id=user.id,
        book_id=book.id,
        quantity=1,
        returned_quantity=0
    )

    db.session.add(borrowing)
    db.session.commit()

    return jsonify({
        "message": f"{username} successfully borrowed '{book.title}'! Remaining copies: {stock.quantity}"
    }), 200

