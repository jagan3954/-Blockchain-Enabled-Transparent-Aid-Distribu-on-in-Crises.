import os
import sqlite3
import hashlib
import qrcode
from datetime import datetime
from functools import wraps
from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, g, jsonify, session
)

# ──────────────────────────────────────────────
# App Configuration
# ──────────────────────────────────────────────
app = Flask(__name__)
app.secret_key = "transparent-aid-tracker-secret-key"

DATABASE = os.path.join(app.root_path, "database.db")
QR_FOLDER = os.path.join(app.root_path, "static", "qr")

# Ensure the QR folder exists
os.makedirs(QR_FOLDER, exist_ok=True)

# Valid roles
ROLES = {"admin", "donor", "distributor"}


# ──────────────────────────────────────────────
# Database Helpers
# ──────────────────────────────────────────────

def get_db():
    """Open a new database connection per-request (stored on `g`)."""
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row  # dict-like rows
    return g.db


@app.teardown_appcontext
def close_db(exception):
    """Close the database connection at the end of each request."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Create tables if they don't already exist, and migrate schema."""
    db = sqlite3.connect(DATABASE)
    db.execute("""
        CREATE TABLE IF NOT EXISTS aid_batches (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            aid_id          TEXT    UNIQUE NOT NULL,
            donor_name      TEXT    NOT NULL,
            aid_type        TEXT    NOT NULL,
            quantity        INTEGER NOT NULL,
            created_timestamp TEXT  NOT NULL
        );
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS aid_transactions (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            aid_id          TEXT    NOT NULL,
            action          TEXT    NOT NULL,
            volunteer_name  TEXT,
            location        TEXT,
            latitude        REAL,
            longitude       REAL,
            quantity        INTEGER NOT NULL DEFAULT 0,
            timestamp       TEXT    NOT NULL,
            previous_hash   TEXT    NOT NULL,
            hash            TEXT    NOT NULL
        );
    """)
    db.commit()

    # ── Schema migration: add beneficiary verification columns ──
    existing = {
        row[1]
        for row in db.execute("PRAGMA table_info(aid_transactions)").fetchall()
    }
    migrations = [
        ("verification_status", "TEXT DEFAULT NULL"),
        ("beneficiary_name", "TEXT DEFAULT NULL"),
        ("aadhaar_hash", "TEXT DEFAULT NULL"),
        ("quantity_received", "INTEGER DEFAULT NULL"),
        ("delivery_tx_id", "INTEGER DEFAULT NULL"),
    ]
    for col_name, col_type in migrations:
        if col_name not in existing:
            db.execute(
                f"ALTER TABLE aid_transactions ADD COLUMN {col_name} {col_type}"
            )
    db.commit()

    # Back-fill: any DELIVERED row without a verification_status → PENDING
    db.execute("""
        UPDATE aid_transactions
        SET verification_status = 'PENDING'
        WHERE action = 'DELIVERED' AND verification_status IS NULL
    """)
    db.commit()
    db.close()


# ──────────────────────────────────────────────
# Hashing Utility  (blockchain-style)
# ──────────────────────────────────────────────

def compute_hash(*parts):
    """
    SHA-256 hash of the concatenation of all string parts.
    This mimics a simplified blockchain block hash.
    """
    raw = "".join(str(p) for p in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def hash_aadhaar(raw_aadhaar):
    """Return SHA-256 hex digest of a raw Aadhaar number. Never stores raw."""
    return hashlib.sha256(raw_aadhaar.strip().encode("utf-8")).hexdigest()


# ──────────────────────────────────────────────
# Generate Next Aid ID
# ──────────────────────────────────────────────

def next_aid_id():
    """Return the next sequential aid ID like AID-1001, AID-1002, …"""
    db = get_db()
    row = db.execute("SELECT MAX(id) AS max_id FROM aid_batches").fetchone()
    next_num = (row["max_id"] or 0) + 1001
    return f"AID-{next_num}"


# ──────────────────────────────────────────────
# Role Helpers
# ──────────────────────────────────────────────

def get_role():
    """Return the current user's role from session, or None."""
    return session.get("role")


def login_required(f):
    """Decorator: redirect to login if no session role."""
    @wraps(f)
    def decorated(*args, **kwargs):
        if "role" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated


def role_required(*allowed_roles):
    """
    Decorator: for POST/write actions.
    If the user doesn't have a permitted role, flash an error and redirect.
    """
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            role = get_role()
            if role not in allowed_roles:
                flash("You don't have permission to perform this action.", "error")
                return redirect(request.referrer or url_for("dashboard"))
            return f(*args, **kwargs)
        return decorator
    return decorator


@app.context_processor
def inject_role():
    """Make `role` available in every template."""
    return {"role": get_role()}


# ──────────────────────────────────────────────
# Routes
# ──────────────────────────────────────────────

@app.route("/")
def index():
    """Redirect root to dashboard (or login if not logged in)."""
    if "role" not in session:
        return redirect(url_for("login"))
    return redirect(url_for("dashboard"))


# ──── LOGIN / LOGOUT ─────────────────────────

@app.route("/login", methods=["GET", "POST"])
def login():
    """Role selection page."""
    if request.method == "POST":
        role = request.form.get("role", "").strip().lower()
        if role not in ROLES:
            flash("Invalid role selected.", "error")
            return redirect(url_for("login"))
        session["role"] = role
        flash(f"Logged in as {role.title()}.", "success")
        # Redirect to appropriate home page
        if role == "donor":
            return redirect(url_for("create"))
        elif role == "distributor":
            return redirect(url_for("distributor"))
        else:
            return redirect(url_for("dashboard"))
    return render_template("login.html")


@app.route("/logout")
def logout():
    """Clear session and return to login."""
    session.clear()
    flash("Logged out successfully.", "success")
    return redirect(url_for("login"))


# ──── 1) CREATE AID ──────────────────────────

@app.route("/create", methods=["GET", "POST"])
@login_required
def create():
    """
    GET  → display the 'Create Aid Batch' form.
    POST → validate, hash, insert, generate QR, and show result.
    """
    if request.method == "POST":
        # Only admin and donor can create
        if get_role() not in ("admin", "donor"):
            flash("You don't have permission to create aid batches.", "error")
            return redirect(url_for("create"))

        donor_name = request.form.get("donor_name", "").strip()
        aid_type   = request.form.get("aid_type", "").strip()
        quantity   = request.form.get("quantity", "").strip()

        # ── Basic validation ──
        if not donor_name or not aid_type or not quantity:
            flash("All fields are required.", "error")
            return redirect(url_for("create"))
        try:
            quantity = int(quantity)
            if quantity <= 0:
                raise ValueError
        except ValueError:
            flash("Quantity must be a positive integer.", "error")
            return redirect(url_for("create"))

        db = get_db()
        aid_id    = next_aid_id()
        timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")

        # ── Blockchain-style hashing ──
        previous_hash = "0"  # genesis block
        block_hash = compute_hash(previous_hash, aid_id, donor_name, timestamp)

        # ── Insert into aid_batches ──
        db.execute(
            """INSERT INTO aid_batches
               (aid_id, donor_name, aid_type, quantity, created_timestamp)
               VALUES (?, ?, ?, ?, ?)""",
            (aid_id, donor_name, aid_type, quantity, timestamp),
        )

        # ── Insert genesis transaction (with full quantity) ──
        db.execute(
            """INSERT INTO aid_transactions
               (aid_id, action, volunteer_name, location,
                latitude, longitude, quantity, timestamp, previous_hash, hash)
               VALUES (?, 'CREATED', ?, ?, NULL, NULL, ?, ?, ?, ?)""",
            (aid_id, donor_name, "Origin", quantity, timestamp, previous_hash, block_hash),
        )
        db.commit()

        # ── Generate QR code ──
        qr_img = qrcode.make(aid_id)
        qr_path = os.path.join(QR_FOLDER, f"{aid_id}.png")
        qr_img.save(qr_path)

        flash(f"Aid batch {aid_id} created successfully!", "success")
        return render_template(
            "create.html",
            success=True,
            aid_id=aid_id,
            qr_image=f"qr/{aid_id}.png",
        )

    return render_template("create.html", success=False)


# ──── 2) DISTRIBUTE AID ─────────────────────

@app.route("/distribute/<aid_id>", methods=["GET", "POST"])
@login_required
def distribute(aid_id):
    """
    GET  → show the distribution form (captures geolocation via JS).
    POST → record a DELIVERED transaction block with partial quantity.
    """
    db = get_db()
    batch = db.execute(
        "SELECT * FROM aid_batches WHERE aid_id = ?", (aid_id,)
    ).fetchone()

    if batch is None:
        flash("Aid batch not found.", "error")
        return redirect(url_for("dashboard"))

    # ── Calculate remaining quantity ──
    total_qty = batch["quantity"]
    delivered_row = db.execute(
        """SELECT COALESCE(SUM(quantity), 0) AS delivered
           FROM aid_transactions
           WHERE aid_id = ? AND action = 'DELIVERED'""",
        (aid_id,),
    ).fetchone()
    remaining_qty = total_qty - delivered_row["delivered"]

    if request.method == "POST":
        # Only admin can use the old distribute route
        if get_role() != "admin":
            flash("You don't have permission to distribute from this page.", "error")
            return redirect(url_for("distribute", aid_id=aid_id))

        volunteer_name = request.form.get("volunteer_name", "").strip()
        latitude       = request.form.get("latitude", "").strip()
        longitude      = request.form.get("longitude", "").strip()
        location       = request.form.get("location", "").strip() or "Unknown"
        dist_qty       = request.form.get("quantity", "").strip()

        # ── Validation ──
        if not volunteer_name:
            flash("Volunteer name is required.", "error")
            return redirect(url_for("distribute", aid_id=aid_id))

        try:
            dist_qty = int(dist_qty)
            if dist_qty <= 0:
                raise ValueError
        except (ValueError, TypeError):
            flash("Quantity must be a positive integer.", "error")
            return redirect(url_for("distribute", aid_id=aid_id))

        if dist_qty > remaining_qty:
            flash(f"Only {remaining_qty} units remaining. Cannot distribute {dist_qty}.", "error")
            return redirect(url_for("distribute", aid_id=aid_id))

        # Parse coordinates (may be empty if user denied geolocation)
        try:
            lat = float(latitude) if latitude else None
            lon = float(longitude) if longitude else None
        except ValueError:
            lat, lon = None, None

        timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")

        # ── Get the latest hash for this aid_id ──
        last_tx = db.execute(
            """SELECT hash FROM aid_transactions
               WHERE aid_id = ? ORDER BY id DESC LIMIT 1""",
            (aid_id,),
        ).fetchone()
        previous_hash = last_tx["hash"] if last_tx else "0"

        block_hash = compute_hash(
            previous_hash, aid_id, volunteer_name, location, timestamp
        )

        # ── Insert new DELIVERED transaction with PENDING verification ──
        db.execute(
            """INSERT INTO aid_transactions
               (aid_id, action, volunteer_name, location,
                latitude, longitude, quantity, timestamp,
                previous_hash, hash, verification_status)
               VALUES (?, 'DELIVERED', ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING')""",
            (aid_id, volunteer_name, location, lat, lon,
             dist_qty, timestamp, previous_hash, block_hash),
        )
        db.commit()

        flash(f"{dist_qty} units of {aid_id} delivered to {volunteer_name}! Awaiting beneficiary confirmation.", "success")
        return redirect(url_for("dashboard"))

    return render_template("distribute.html", batch=batch, remaining_qty=remaining_qty)


# ──── 3) DASHBOARD ───────────────────────────

@app.route("/dashboard")
@login_required
def dashboard():
    """Overview page: total batches, deliveries, verification stats, and per-batch status."""
    db = get_db()

    total_batches = db.execute(
        "SELECT COUNT(*) AS c FROM aid_batches"
    ).fetchone()["c"]

    total_delivered = db.execute(
        "SELECT COUNT(*) AS c FROM aid_transactions WHERE action = 'DELIVERED'"
    ).fetchone()["c"]

    total_verified = db.execute(
        "SELECT COUNT(*) AS c FROM aid_transactions WHERE action = 'DELIVERED' AND verification_status = 'VERIFIED'"
    ).fetchone()["c"]

    total_pending = db.execute(
        "SELECT COUNT(*) AS c FROM aid_transactions WHERE action = 'DELIVERED' AND verification_status = 'PENDING'"
    ).fetchone()["c"]

    total_discrepancy = db.execute(
        "SELECT COUNT(*) AS c FROM aid_transactions WHERE action = 'DELIVERED' AND verification_status = 'DISCREPANCY'"
    ).fetchone()["c"]

    # All batches with delivered qty and remaining qty
    batches = db.execute("""
        SELECT b.*,
               COALESCE(
                   (SELECT SUM(t.quantity) FROM aid_transactions t
                    WHERE t.aid_id = b.aid_id AND t.action = 'DELIVERED'), 0
               ) AS delivered_qty,
               (SELECT t.action FROM aid_transactions t
                WHERE t.aid_id = b.aid_id
                ORDER BY t.id DESC LIMIT 1) AS latest_action
        FROM aid_batches b
        ORDER BY b.id DESC
    """).fetchall()

    # Per-batch verification summary
    batch_verification = {}
    for b in batches:
        aid_id = b["aid_id"]
        rows = db.execute("""
            SELECT verification_status, COUNT(*) AS cnt
            FROM aid_transactions
            WHERE aid_id = ? AND action = 'DELIVERED'
            GROUP BY verification_status
        """, (aid_id,)).fetchall()
        summary = {}
        for r in rows:
            if r["verification_status"]:
                summary[r["verification_status"]] = r["cnt"]
        batch_verification[aid_id] = summary

    return render_template(
        "dashboard.html",
        total_batches=total_batches,
        total_delivered=total_delivered,
        total_verified=total_verified,
        total_pending=total_pending,
        total_discrepancy=total_discrepancy,
        batches=batches,
        batch_verification=batch_verification,
    )


# ──── 4) PUBLIC LEDGER ───────────────────────

@app.route("/ledger")
@login_required
def ledger():
    """Display every transaction block — viewable by all roles."""
    db = get_db()
    created = db.execute(
        "SELECT * FROM aid_transactions WHERE action = 'CREATED' ORDER BY id ASC"
    ).fetchall()

    # For DELIVERED, also grab the linked CONFIRMED row if it exists
    delivered_raw = db.execute(
        "SELECT * FROM aid_transactions WHERE action = 'DELIVERED' ORDER BY id ASC"
    ).fetchall()

    delivered = []
    for d in delivered_raw:
        row = dict(d)
        # Find matching CONFIRMED block
        confirmed = db.execute(
            "SELECT * FROM aid_transactions WHERE action = 'CONFIRMED' AND delivery_tx_id = ?",
            (d["id"],)
        ).fetchone()
        row["confirmed"] = dict(confirmed) if confirmed else None
        delivered.append(row)

    confirmed_all = db.execute(
        "SELECT * FROM aid_transactions WHERE action = 'CONFIRMED' ORDER BY id ASC"
    ).fetchall()

    return render_template(
        "ledger.html",
        created=created,
        delivered=delivered,
        confirmed=confirmed_all,
    )


# ──── 5) VERIFY BLOCKCHAIN ──────────────────

@app.route("/verify")
@login_required
def verify():
    """
    Re-compute each hash from its inputs and compare.
    If any mismatch ⇒ Tampering Detected.
    """
    db = get_db()
    transactions = db.execute(
        "SELECT * FROM aid_transactions ORDER BY id ASC"
    ).fetchall()

    created_results = []
    delivered_results = []
    confirmed_results = []
    valid = True

    for tx in transactions:
        # Reconstruct the hash with the same inputs used at creation time
        if tx["action"] == "CREATED":
            expected = compute_hash(
                tx["previous_hash"], tx["aid_id"],
                tx["volunteer_name"], tx["timestamp"],
            )
        elif tx["action"] == "CONFIRMED":
            expected = compute_hash(
                tx["previous_hash"], tx["aid_id"],
                tx["beneficiary_name"], tx["aadhaar_hash"], tx["timestamp"],
            )
        else:  # DELIVERED
            expected = compute_hash(
                tx["previous_hash"], tx["aid_id"],
                tx["volunteer_name"], tx["location"], tx["timestamp"],
            )

        match = expected == tx["hash"]
        if not match:
            valid = False

        entry = {
            "id": tx["id"],
            "aid_id": tx["aid_id"],
            "action": tx["action"],
            "expected_hash": expected,
            "stored_hash": tx["hash"],
            "match": match,
            "verification_status": tx["verification_status"],
        }

        if tx["action"] == "CREATED":
            created_results.append(entry)
        elif tx["action"] == "CONFIRMED":
            confirmed_results.append(entry)
        else:
            delivered_results.append(entry)

    return render_template(
        "verify.html",
        created_results=created_results,
        delivered_results=delivered_results,
        confirmed_results=confirmed_results,
        valid=valid,
    )


# ──── 6) DISTRIBUTOR (QR SCAN → DISTRIBUTE) ──

@app.route("/distributor")
@login_required
def distributor():
    """Render the QR-code scanner page for distributors."""
    return render_template("distributor.html")


@app.route("/api/lookup/<aid_id>")
@login_required
def api_lookup(aid_id):
    """Return batch info as JSON so the scanner page can populate the form."""
    db = get_db()
    batch = db.execute(
        "SELECT * FROM aid_batches WHERE aid_id = ?", (aid_id,)
    ).fetchone()

    if batch is None:
        return jsonify({"error": "Aid batch not found."}), 404

    delivered_row = db.execute(
        """SELECT COALESCE(SUM(quantity), 0) AS delivered
           FROM aid_transactions
           WHERE aid_id = ? AND action = 'DELIVERED'""",
        (aid_id,),
    ).fetchone()
    remaining = batch["quantity"] - delivered_row["delivered"]

    return jsonify({
        "aid_id": batch["aid_id"],
        "donor_name": batch["donor_name"],
        "aid_type": batch["aid_type"],
        "quantity": batch["quantity"],
        "delivered": delivered_row["delivered"],
        "remaining": remaining,
    })


@app.route("/distributor/deliver", methods=["POST"])
@login_required
def distributor_deliver():
    """Handle delivery — returns JSON for AJAX or redirects for form POST."""
    # Only admin and distributor can deliver
    if get_role() not in ("admin", "distributor"):
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return jsonify({"error": "Permission denied."}), 403
        flash("You don't have permission to distribute.", "error")
        return redirect(url_for("distributor"))

    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

    aid_id         = request.form.get("aid_id", "").strip()
    volunteer_name = request.form.get("volunteer_name", "").strip()
    latitude       = request.form.get("latitude", "").strip()
    longitude      = request.form.get("longitude", "").strip()
    location       = request.form.get("location", "").strip() or "Unknown"
    dist_qty       = request.form.get("quantity", "").strip()

    db = get_db()
    batch = db.execute(
        "SELECT * FROM aid_batches WHERE aid_id = ?", (aid_id,)
    ).fetchone()

    if batch is None:
        msg = "Aid batch not found."
        if is_ajax:
            return jsonify({"error": msg}), 404
        flash(msg, "error")
        return redirect(url_for("distributor"))

    # Calculate remaining
    delivered_row = db.execute(
        """SELECT COALESCE(SUM(quantity), 0) AS delivered
           FROM aid_transactions
           WHERE aid_id = ? AND action = 'DELIVERED'""",
        (aid_id,),
    ).fetchone()
    remaining_qty = batch["quantity"] - delivered_row["delivered"]

    if not volunteer_name:
        msg = "Volunteer name is required."
        if is_ajax:
            return jsonify({"error": msg}), 400
        flash(msg, "error")
        return redirect(url_for("distributor"))

    try:
        dist_qty = int(dist_qty)
        if dist_qty <= 0:
            raise ValueError
    except (ValueError, TypeError):
        msg = "Quantity must be a positive integer."
        if is_ajax:
            return jsonify({"error": msg}), 400
        flash(msg, "error")
        return redirect(url_for("distributor"))

    if dist_qty > remaining_qty:
        msg = f"Only {remaining_qty} units remaining. Cannot distribute {dist_qty}."
        if is_ajax:
            return jsonify({"error": msg}), 400
        flash(msg, "error")
        return redirect(url_for("distributor"))

    try:
        lat = float(latitude) if latitude else None
        lon = float(longitude) if longitude else None
    except ValueError:
        lat, lon = None, None

    timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")

    last_tx = db.execute(
        """SELECT hash FROM aid_transactions
           WHERE aid_id = ? ORDER BY id DESC LIMIT 1""",
        (aid_id,),
    ).fetchone()
    previous_hash = last_tx["hash"] if last_tx else "0"

    block_hash = compute_hash(
        previous_hash, aid_id, volunteer_name, location, timestamp
    )

    # Insert DELIVERED with PENDING verification status
    db.execute(
        """INSERT INTO aid_transactions
           (aid_id, action, volunteer_name, location,
            latitude, longitude, quantity, timestamp,
            previous_hash, hash, verification_status)
           VALUES (?, 'DELIVERED', ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING')""",
        (aid_id, volunteer_name, location, lat, lon,
         dist_qty, timestamp, previous_hash, block_hash),
    )
    db.commit()

    new_remaining = remaining_qty - dist_qty
    msg = f"{dist_qty} units of {aid_id} delivered by {volunteer_name}! Awaiting confirmation."

    if is_ajax:
        return jsonify({
            "success": True,
            "message": msg,
            "remaining": new_remaining,
            "delivered": delivered_row["delivered"] + dist_qty,
        })

    flash(msg, "success")
    return redirect(url_for("distributor"))


# ──── 7) BENEFICIARY CONFIRMATION ────────────

@app.route("/beneficiary-confirm/<aid_id>", methods=["GET", "POST"])
@login_required
def beneficiary_confirm(aid_id):
    """
    GET  → show pending deliveries for this batch + confirmation form.
    POST → create CONFIRMED block, update DELIVERED tx verification status.
    """
    db = get_db()
    batch = db.execute(
        "SELECT * FROM aid_batches WHERE aid_id = ?", (aid_id,)
    ).fetchone()

    if batch is None:
        flash("Aid batch not found.", "error")
        return redirect(url_for("dashboard"))

    # Get all DELIVERED transactions with PENDING status
    pending_deliveries = db.execute(
        """SELECT * FROM aid_transactions
           WHERE aid_id = ? AND action = 'DELIVERED' AND verification_status = 'PENDING'
           ORDER BY id DESC""",
        (aid_id,),
    ).fetchall()

    if request.method == "POST":
        delivery_tx_id   = request.form.get("delivery_tx_id", "").strip()
        beneficiary_name = request.form.get("beneficiary_name", "").strip()
        raw_aadhaar      = request.form.get("aadhaar_number", "").strip()
        qty_received     = request.form.get("quantity_received", "").strip()

        # Validation
        if not beneficiary_name:
            flash("Beneficiary name is required.", "error")
            return redirect(url_for("beneficiary_confirm", aid_id=aid_id))

        if not raw_aadhaar or len(raw_aadhaar) != 12 or not raw_aadhaar.isdigit():
            flash("Aadhaar number must be exactly 12 digits.", "error")
            return redirect(url_for("beneficiary_confirm", aid_id=aid_id))

        try:
            qty_received = int(qty_received)
            if qty_received < 0:
                raise ValueError
        except (ValueError, TypeError):
            flash("Quantity received must be a non-negative integer.", "error")
            return redirect(url_for("beneficiary_confirm", aid_id=aid_id))

        try:
            delivery_tx_id = int(delivery_tx_id)
        except (ValueError, TypeError):
            flash("Invalid delivery selection.", "error")
            return redirect(url_for("beneficiary_confirm", aid_id=aid_id))

        # Fetch the DELIVERED transaction
        delivery_tx = db.execute(
            """SELECT * FROM aid_transactions
               WHERE id = ? AND aid_id = ? AND action = 'DELIVERED'
                 AND verification_status = 'PENDING'""",
            (delivery_tx_id, aid_id),
        ).fetchone()

        if delivery_tx is None:
            flash("Delivery not found or already confirmed.", "error")
            return redirect(url_for("beneficiary_confirm", aid_id=aid_id))

        # Hash the Aadhaar number (never store raw)
        aadhaar_hashed = hash_aadhaar(raw_aadhaar)

        # Compare quantities
        volunteer_qty = delivery_tx["quantity"]
        if qty_received == volunteer_qty:
            status = "VERIFIED"
        else:
            status = "DISCREPANCY"

        timestamp = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")

        # Get latest hash in the chain for this aid_id
        last_tx = db.execute(
            """SELECT hash FROM aid_transactions
               WHERE aid_id = ? ORDER BY id DESC LIMIT 1""",
            (aid_id,),
        ).fetchone()
        previous_hash = last_tx["hash"] if last_tx else "0"

        # Compute block hash for the CONFIRMED block
        block_hash = compute_hash(
            previous_hash, aid_id, beneficiary_name, aadhaar_hashed, timestamp
        )

        # Insert CONFIRMED transaction block
        db.execute(
            """INSERT INTO aid_transactions
               (aid_id, action, volunteer_name, location, latitude, longitude,
                quantity, timestamp, previous_hash, hash,
                verification_status, beneficiary_name, aadhaar_hash,
                quantity_received, delivery_tx_id)
               VALUES (?, 'CONFIRMED', ?, NULL, NULL, NULL,
                       ?, ?, ?, ?,
                       ?, ?, ?, ?, ?)""",
            (aid_id, beneficiary_name, qty_received, timestamp,
             previous_hash, block_hash,
             status, beneficiary_name, aadhaar_hashed,
             qty_received, delivery_tx_id),
        )

        # Update the original DELIVERED transaction's verification status
        db.execute(
            "UPDATE aid_transactions SET verification_status = ? WHERE id = ?",
            (status, delivery_tx_id),
        )
        db.commit()

        if status == "VERIFIED":
            flash(f"✅ Delivery confirmed! Quantities match ({qty_received} units).", "success")
        else:
            flash(
                f"⚠️ Discrepancy detected! Volunteer reported {volunteer_qty} units, "
                f"beneficiary received {qty_received} units.",
                "error",
            )
        return redirect(url_for("beneficiary_confirm", aid_id=aid_id))

    # Also get already confirmed ones for display
    confirmed_deliveries = db.execute(
        """SELECT d.*, c.beneficiary_name AS conf_beneficiary,
                  c.quantity_received AS conf_qty,
                  c.verification_status AS conf_status,
                  c.timestamp AS conf_timestamp
           FROM aid_transactions d
           LEFT JOIN aid_transactions c
             ON c.delivery_tx_id = d.id AND c.action = 'CONFIRMED'
           WHERE d.aid_id = ? AND d.action = 'DELIVERED'
             AND d.verification_status IN ('VERIFIED', 'DISCREPANCY')
           ORDER BY d.id DESC""",
        (aid_id,),
    ).fetchall()

    return render_template(
        "beneficiary_confirm.html",
        batch=batch,
        pending=pending_deliveries,
        confirmed=confirmed_deliveries,
    )


# ──────────────────────────────────────────────
# Entry Point
# ──────────────────────────────────────────────

if __name__ == "__main__":
    init_db()
    app.run(host="0.0.0.0", port=5000, debug=False)