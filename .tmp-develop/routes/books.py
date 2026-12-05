from flask import Blueprint, render_template, redirect, url_for, request
from flask_login import login_required
from database import get_db_connection
books = Blueprint("books", __name__)

@books.route("/")
def index():
    conn = get_db_connection()
    search = request.args.get("search", "")
    fields = request.args.getlist("field")
    sort = request.args.get("sort")

    query = """
        SELECT books.*, COALESCE(book_quantities.quantity, 10) AS stock
        FROM books
        LEFT JOIN book_quantities ON books.id = book_quantities.book_id
    """
    params = []

    allowed = ["title", "author", "genre", "year"]
    conditions = []

    if search:
        for field in fields or ["title"]:
            if field in allowed:
                conditions.append(f"CAST(books.{field} AS TEXT) LIKE ?")
                params.append(f"%{search}%")

        if conditions:
            query += " WHERE " + " OR ".join(conditions)

    if sort in ("asc", "desc"):
        query += f" ORDER BY books.year {sort.upper()}"

    books = conn.execute(query, params).fetchall()

    popular_books = conn.execute("""
        SELECT 
            books.id,
            books.title,
            books.image,
            ROUND(AVG(review.rating), 1) AS average_rating,
            COUNT(review.id) AS review_count
        FROM books
        JOIN review ON books.id = review.book_id
        GROUP BY books.id
        ORDER BY AVG(review.rating) DESC, COUNT(review.id) DESC
        LIMIT 5;
    """).fetchall()

    conn.close()

    return render_template(
        "index.html", books=books, count=len(books), search=search, popular_books=popular_books
    )


@books.route("/add", methods=["GET", "POST"])
@login_required
def add():
    if request.method == "POST":
        data = tuple(request.form.get(key, "") for key in
                     ("image", "title", "author", "year", "genre"))

        conn = get_db_connection()
        cursor = conn.execute("""
            INSERT INTO books (image, title, author, year, genre)
            VALUES (?, ?, ?, ?, ?)
        """, data)

        conn.execute(
            "INSERT INTO book_quantities (book_id, quantity) VALUES (?, 10)",
            (cursor.lastrowid,)
        )
        conn.commit()
        conn.close()

        flash("New book was successfully added.", "success")
        return redirect(url_for("index"))

    return render_template("add.html")


@books.route("/edit/<int:id>", methods=["GET", "POST"])
@login_required
def edit(id):
    conn = get_db_connection()
    book = conn.execute("SELECT * FROM books WHERE id = ?", (id,)).fetchone()

    if book is None:
        conn.close()
        flash("Book not found.", "error")
        return redirect(url_for("index"))

    if request.method == "POST":
        data = tuple(request.form.get(key, "") for key in
                     ("image", "title", "author", "year", "genre"))

        conn.execute("""
            UPDATE books SET image=?, title=?, author=?, year=?, genre=?
            WHERE id=?
        """, (*data, id))
        conn.commit()
        conn.close()

        flash("Book was successfully updated.", "success")
        return redirect(url_for("index"))

    conn.close()
    return render_template("edit.html", book=book)


@books.route("/delete/<int:id>", methods=["GET", "POST"])
@login_required
def delete(id):
    conn = get_db_connection()
    conn.execute("DELETE FROM cart WHERE book_id = ?", (id,))
    conn.execute("DELETE FROM book_quantities WHERE book_id = ?", (id,))
    conn.execute("DELETE FROM books WHERE id = ?", (id,))
    conn.commit()
    conn.close()

    flash("Book was successfully deleted.", "success")
    return redirect(url_for("index"))




@books.route("/review/<int:book_id>", methods=["GET", "POST"])
@login_required
def review(book_id):
    conn = get_db_connection()
    book = conn.execute(
        "SELECT * FROM books WHERE id = ?", (book_id,)
    ).fetchone()
    if book is None:
        conn.close()
        flash("Book not found.", "error")
        return redirect(url_for("index"))
    if request.method == "POST":
        rating = request.form.get("rating", type=int)
        comment = request.form.get("comment", "").strip()

        if rating is None or rating < 1 or rating > 5 or not comment:
            flash("Invalid rating.", "error")
        else:
            try:
                conn.execute("""
                    INSERT INTO review (user_id, book_id, rating, comment)
                    VALUES (?, ?, ?, ?)
                """, (session["user_id"], book_id, rating, comment))
                conn.commit()
                flash("Review submitted.", "success")
                conn.close()
                return redirect(url_for("index"))
            except sqlite3.IntegrityError:
                flash("You already reviewed this book.", "error")

    reviews = conn.execute("""
        SELECT review.rating, review.comment, users.username
        FROM review
        JOIN users ON review.user_id = users.id
        WHERE review.book_id = ?
        ORDER BY review.id DESC
    """, (book_id,)).fetchall()

    conn.close()
    return render_template("review.html", book=book, reviews=reviews)