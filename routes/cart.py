from flask import Blueprint
from flask_login import login_required
from database import get_db_connection
cart = Blueprint("cart", __name__)


@cart.route("/cart")
@login_required
def view_cart():
    conn = get_db_connection()
    items = conn.execute("""
        SELECT cart.id, cart.book_id, cart.quantity, books.title, books.image,
               book_quantities.quantity AS stock
        FROM cart
        JOIN books ON books.id = cart.book_id
        JOIN book_quantities ON books.id = book_quantities.book_id
        WHERE cart.user_id = ?
    """, (session["user_id"],)).fetchall()
    conn.close()

    return render_template("cart.html", items=items)


@cart.route("/cart/remove/<int:cart_id>", methods=["POST"])
@login_required
def remove_from_cart(cart_id):
    conn = get_db_connection()
    conn.execute(
        "DELETE FROM cart WHERE id=? AND user_id=?",
        (cart_id, session["user_id"])
    )
    conn.commit()
    conn.close()

    flash("Book removed from cart.", "success")
    return redirect(url_for("view_cart"))


@cart.route("/cart/add/<int:book_id>", methods=["POST"])
@login_required
def add_to_cart(book_id):
    try:
        quantity = int(request.form.get("quantity", 1))
        if quantity < 1:
            raise ValueError
    except (ValueError, TypeError):
        flash("Invalid quantity.", "error")
        return redirect(url_for("index"))

    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")
        book = conn.execute(
            "SELECT quantity FROM book_quantities WHERE book_id=?",
            (book_id,)
        ).fetchone()

        if not book:
            flash("Book not found.", "error")
        else:
            existing = conn.execute(
                "SELECT quantity FROM cart WHERE user_id=? AND book_id=?",
                (session["user_id"], book_id)
            ).fetchone()

            current = existing["quantity"] if existing else 0

            if current + quantity > book["quantity"]:
                flash(f"Not enough stock. Available: {book['quantity']}.", "error")
            else:
                conn.execute("""
                    INSERT INTO cart (user_id, book_id, quantity)
                    VALUES (?, ?, ?)
                    ON CONFLICT(user_id, book_id)
                    DO UPDATE SET quantity = quantity + excluded.quantity
                """, (session["user_id"], book_id, quantity))
                flash("Book added to cart successfully.", "success")

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return redirect(url_for("index"))


@cart.route("/checkout", methods=["POST"])
@login_required
def checkout():
    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")
        user_id = session["user_id"]

        items = conn.execute("""
            SELECT cart.book_id, cart.quantity, book_quantities.quantity AS stock
            FROM cart
            JOIN book_quantities ON cart.book_id = book_quantities.book_id
            WHERE cart.user_id = ?
        """, (user_id,)).fetchall()

        if not items:
            conn.rollback()
            flash("Your cart is empty.", "error")
            return redirect(url_for("view_cart"))

        if any(item["quantity"] > item["stock"] for item in items):
            conn.rollback()
            flash("Not enough books in stock.", "error")
            return redirect(url_for("view_cart"))

        for item in items:
            conn.execute("""
                INSERT INTO borrowings (user_id, book_id, quantity)
                VALUES (?, ?, ?)
            """, (user_id, item["book_id"], item["quantity"]))

            conn.execute("""
                UPDATE book_quantities SET quantity = quantity - ?
                WHERE book_id = ?
            """, (item["quantity"], item["book_id"]))

        conn.execute("DELETE FROM cart WHERE user_id = ?", (user_id,))
        conn.commit()
        flash("Books borrowed successfully!", "success")

    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return redirect(url_for("my_borrowings"))


@cart.route("/my_borrowings")
@login_required
def my_borrowings():
    conn = get_db_connection()
    borrowings = conn.execute("""
        SELECT borrowings.id, books.title, borrowings.quantity,
               borrowings.returned_quantity, borrowings.borrowed_at
        FROM borrowings
        JOIN books ON books.id = borrowings.book_id
        WHERE borrowings.user_id = ?
    """, (session["user_id"],)).fetchall()
    conn.close()

    return render_template("my_borrowings.html", borrowings=borrowings)