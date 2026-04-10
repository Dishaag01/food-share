"""
FoodShare Backend API
Flask REST API with JWT authentication for surplus food distribution.
"""

from flask import Flask, jsonify, request, g
import sqlite3
import jwt
import hashlib
import hmac
import math
import os
import uuid
from datetime import datetime, timedelta
from functools import wraps

app = Flask(__name__)

@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
    return response

@app.route("/", methods=["OPTIONS"])
@app.route("/<path:path>", methods=["OPTIONS"])
def options_handler(path=""):
    return jsonify({}), 200

# ── Config ─────────────────────────────────────────────────────────────────
SECRET_KEY = os.environ.get("SECRET_KEY", "foodshare-dev-secret-change-in-production")
DB_PATH = os.environ.get("DB_PATH", "foodshare.db")
TOKEN_EXPIRY_HOURS = 24


# ── Database ────────────────────────────────────────────────────────────────
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row  # return dict-like rows
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db:
        db.close()


def init_db():
    """Create tables and insert sample data."""
    with app.app_context():
        db = get_db()
        db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id        TEXT PRIMARY KEY,
                name      TEXT NOT NULL,
                email     TEXT UNIQUE NOT NULL,
                password  TEXT NOT NULL,
                user_type TEXT NOT NULL CHECK(user_type IN ('business','ngo','individual')),
                created_at TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS food_posts (
                id          TEXT PRIMARY KEY,
                business_id TEXT NOT NULL REFERENCES users(id),
                item_name   TEXT NOT NULL,
                quantity    TEXT NOT NULL,
                expiry_date TEXT NOT NULL,
                latitude    REAL NOT NULL,
                longitude   REAL NOT NULL,
                image_url   TEXT,
                status      TEXT DEFAULT 'available' CHECK(status IN ('available','claimed','delivered')),
                created_at  TEXT DEFAULT (datetime('now')),
                description TEXT
            );

            CREATE TABLE IF NOT EXISTS claims (
                id           TEXT PRIMARY KEY,
                food_post_id TEXT NOT NULL REFERENCES food_posts(id),
                claimer_id   TEXT NOT NULL REFERENCES users(id),
                claim_date   TEXT DEFAULT (datetime('now')),
                status       TEXT DEFAULT 'active' CHECK(status IN ('active','delivered','cancelled'))
            );
        """)
        db.commit()
        _seed_sample_data(db)


def _seed_sample_data(db):
    """Insert sample users and food posts (skip if data already exists)."""
    if db.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0:
        return  # already seeded

    # Hash passwords
    pw = lambda p: hash_password(p)

    businesses = [
        (str(uuid.uuid4()), "Green Bistro", "bistro@example.com", pw("password123"), "business"),
        (str(uuid.uuid4()), "Sunrise Bakery", "bakery@example.com", pw("password123"), "business"),
    ]
    ngos = [
        (str(uuid.uuid4()), "City Food Bank",   "foodbank@example.com",  pw("password123"), "ngo"),
        (str(uuid.uuid4()), "Helping Hands NGO","helpinghands@example.com", pw("password123"), "ngo"),
    ]

    db.executemany(
        "INSERT INTO users (id,name,email,password,user_type) VALUES (?,?,?,?,?)",
        businesses + ngos
    )

    b1_id, b2_id = businesses[0][0], businesses[1][0]

    food_posts = [
        (str(uuid.uuid4()), b1_id, "Vegetable Curry", "10 portions",
         "2025-12-31", 12.9716, 77.5946, None, "available", "Freshly made, mild spice"),
        (str(uuid.uuid4()), b1_id, "Mixed Salad Boxes", "20 boxes",
         "2025-12-30", 12.9720, 77.5950, None, "available", "Pre-packed salad, vegan friendly"),
        (str(uuid.uuid4()), b2_id, "Assorted Bread Loaves", "15 loaves",
         "2025-12-30", 12.9680, 77.5900, None, "available", "Sourdough and whole wheat"),
    ]
    db.executemany(
        """INSERT INTO food_posts
           (id,business_id,item_name,quantity,expiry_date,latitude,longitude,image_url,status,description)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        food_posts
    )
    db.commit()
    print("✅ Sample data seeded.")


# ── Auth helpers ─────────────────────────────────────────────────────────────
def generate_token(user_id, user_type):
    payload = {
        "user_id": user_id,
        "user_type": user_type,
        "exp": datetime.utcnow() + timedelta(hours=TOKEN_EXPIRY_HOURS),
        "iat": datetime.utcnow(),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm="HS256")


def decode_token(token):
    return jwt.decode(token, SECRET_KEY, algorithms=["HS256"])


def login_required(f):
    """Decorator: reject requests without a valid JWT."""
    @wraps(f)
    def decorated(*args, **kwargs):
        auth_header = request.headers.get("Authorization", "")
        token = auth_header.removeprefix("Bearer ").strip()
        if not token:
            return jsonify({"error": "Authentication required. Please log in.", "code": 401}), 401
        try:
            payload = decode_token(token)
            g.current_user_id   = payload["user_id"]
            g.current_user_type = payload["user_type"]
        except jwt.ExpiredSignatureError:
            return jsonify({"error": "Token expired. Please log in again.", "code": 401}), 401
        except jwt.InvalidTokenError:
            return jsonify({"error": "Invalid token.", "code": 401}), 401
        return f(*args, **kwargs)
    return decorated


def business_required(f):
    """Decorator: only business accounts may proceed."""
    @wraps(f)
    @login_required
    def decorated(*args, **kwargs):
        if g.current_user_type != "business":
            return jsonify({"error": "Only business accounts can perform this action.", "code": 403}), 403
        return f(*args, **kwargs)
    return decorated


def claimer_required(f):
    """Decorator: only ngo/individual accounts may claim."""
    @wraps(f)
    @login_required
    def decorated(*args, **kwargs):
        if g.current_user_type not in ("ngo", "individual"):
            return jsonify({"error": "Only NGO or individual accounts can claim food.", "code": 403}), 403
        return f(*args, **kwargs)
    return decorated


def hash_password(password: str) -> str:
    """Hash a password using PBKDF2-HMAC-SHA256 with a random salt."""
    salt = os.urandom(32)
    key  = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 260_000)
    return salt.hex() + ":" + key.hex()


def check_password(password: str, stored: str) -> bool:
    """Verify a password against its stored hash."""
    try:
        salt_hex, key_hex = stored.split(":")
        salt = bytes.fromhex(salt_hex)
        key  = bytes.fromhex(key_hex)
        candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 260_000)
        return hmac.compare_digest(candidate, key)
    except Exception:
        return False


def haversine_km(lat1, lon1, lat2, lon2):
    """Return distance in km between two lat/lon points."""
    R = 6371
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat/2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon/2)**2
    return R * 2 * math.asin(math.sqrt(a))


def row_to_dict(row):
    return dict(row) if row else None


# ── Routes ───────────────────────────────────────────────────────────────────

@app.route("/", methods=["GET"])
def index():
    return jsonify({
        "app": "FoodShare API",
        "version": "1.0",
        "endpoints": {
            "POST /auth/register": "Register a new user",
            "POST /auth/login":    "Login and receive JWT",
            "GET  /auth/me":       "Get current user profile",
            "GET  /food":          "List available food posts [auth]",
            "POST /food":          "Create a food post [business]",
            "GET  /food/<id>":     "Get single food post [auth]",
            "POST /food/<id>/claim":    "Claim a food post [ngo/individual]",
            "POST /food/<id>/deliver":  "Mark as delivered [business]",
            "GET  /claims":        "My claims [auth]",
            "GET  /admin/stats":   "Platform stats [auth]",
        }
    })


# ── Auth ──────────────────────────────────────────────────────────────────────

@app.route("/auth/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}
    name      = (data.get("name") or "").strip()
    email     = (data.get("email") or "").strip().lower()
    password  = data.get("password") or ""
    user_type = (data.get("user_type") or "").strip().lower()

    # Validation
    errors = {}
    if not name:                          errors["name"] = "Name is required."
    if not email or "@" not in email:     errors["email"] = "Valid email is required."
    if len(password) < 6:                 errors["password"] = "Password must be at least 6 characters."
    if user_type not in ("business","ngo","individual"):
        errors["user_type"] = "user_type must be 'business', 'ngo', or 'individual'."
    if errors:
        return jsonify({"error": "Validation failed.", "details": errors}), 400

    db = get_db()
    if db.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone():
        return jsonify({"error": "Email already registered."}), 409

    user_id  = str(uuid.uuid4())
    pw_hash  = hash_password(password)
    db.execute(
        "INSERT INTO users (id,name,email,password,user_type) VALUES (?,?,?,?,?)",
        (user_id, name, email, pw_hash, user_type)
    )
    db.commit()

    token = generate_token(user_id, user_type)
    return jsonify({
        "message": "Registration successful.",
        "token": token,
        "user": {"id": user_id, "name": name, "email": email, "user_type": user_type}
    }), 201


@app.route("/auth/login", methods=["POST"])
def login():
    data     = request.get_json(silent=True) or {}
    email    = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    db   = get_db()
    user = row_to_dict(db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone())
    if not user or not check_password(password, user["password"]):
        return jsonify({"error": "Invalid email or password."}), 401

    token = generate_token(user["id"], user["user_type"])
    return jsonify({
        "message": "Login successful.",
        "token": token,
        "user": {
            "id": user["id"], "name": user["name"],
            "email": user["email"], "user_type": user["user_type"]
        }
    })


@app.route("/auth/me", methods=["GET"])
@login_required
def me():
    db   = get_db()
    user = row_to_dict(
        db.execute("SELECT id,name,email,user_type,created_at FROM users WHERE id=?",
                   (g.current_user_id,)).fetchone()
    )
    if not user:
        return jsonify({"error": "User not found."}), 404
    return jsonify({"user": user})


# ── Food Posts ────────────────────────────────────────────────────────────────

@app.route("/food", methods=["GET"])
@login_required
def list_food():
    """
    GET /food
    Query params:
      status    – filter by status (default: available)
      lat, lon  – your location for distance filtering
      radius_km – max distance in km (default: no limit; requires lat+lon)
    """
    db      = get_db()
    status  = request.args.get("status", "available")
    lat     = request.args.get("lat",  type=float)
    lon     = request.args.get("lon",  type=float)
    radius  = request.args.get("radius_km", type=float)

    rows = db.execute("""
        SELECT fp.*, u.name AS business_name
        FROM food_posts fp
        JOIN users u ON fp.business_id = u.id
        WHERE fp.status = ?
        ORDER BY fp.created_at DESC
    """, (status,)).fetchall()

    posts = []
    for row in rows:
        post = row_to_dict(row)
        if lat and lon:
            post["distance_km"] = round(haversine_km(lat, lon, post["latitude"], post["longitude"]), 2)
            if radius and post["distance_km"] > radius:
                continue
        posts.append(post)

    if lat and lon:
        posts.sort(key=lambda p: p.get("distance_km", 9999))

    return jsonify({"count": len(posts), "posts": posts})


@app.route("/food", methods=["POST"])
@business_required
def create_food():
    data = request.get_json(silent=True) or {}

    item_name   = (data.get("item_name") or "").strip()
    quantity    = (data.get("quantity") or "").strip()
    expiry_date = (data.get("expiry_date") or "").strip()
    latitude    = data.get("latitude")
    longitude   = data.get("longitude")
    image_url   = data.get("image_url", "")
    description = data.get("description", "")

    errors = {}
    if not item_name:   errors["item_name"] = "Item name is required."
    if not quantity:    errors["quantity"]  = "Quantity is required."
    if not expiry_date: errors["expiry_date"] = "Expiry date is required (YYYY-MM-DD)."
    if latitude is None:  errors["latitude"]  = "Latitude is required."
    if longitude is None: errors["longitude"] = "Longitude is required."
    if errors:
        return jsonify({"error": "Validation failed.", "details": errors}), 400

    post_id = str(uuid.uuid4())
    db = get_db()
    db.execute("""
        INSERT INTO food_posts
          (id,business_id,item_name,quantity,expiry_date,latitude,longitude,image_url,description)
        VALUES (?,?,?,?,?,?,?,?,?)
    """, (post_id, g.current_user_id, item_name, quantity, expiry_date,
          latitude, longitude, image_url, description))
    db.commit()

    print(f"🔔 NOTIFICATION: New food post '{item_name}' ({quantity}) posted by business {g.current_user_id}")

    post = row_to_dict(db.execute("SELECT * FROM food_posts WHERE id=?", (post_id,)).fetchone())
    return jsonify({"message": "Food post created.", "post": post}), 201


@app.route("/food/<post_id>", methods=["GET"])
@login_required
def get_food(post_id):
    db   = get_db()
    post = row_to_dict(db.execute("""
        SELECT fp.*, u.name AS business_name, u.email AS business_email
        FROM food_posts fp JOIN users u ON fp.business_id = u.id
        WHERE fp.id = ?
    """, (post_id,)).fetchone())
    if not post:
        return jsonify({"error": "Food post not found."}), 404
    return jsonify({"post": post})


@app.route("/food/<post_id>/claim", methods=["POST"])
@claimer_required
def claim_food(post_id):
    db   = get_db()
    post = row_to_dict(db.execute("SELECT * FROM food_posts WHERE id=?", (post_id,)).fetchone())
    if not post:
        return jsonify({"error": "Food post not found."}), 404
    if post["status"] != "available":
        return jsonify({"error": f"This item is already {post['status']}."}), 409

    # Check if this user already claimed it
    existing = db.execute(
        "SELECT id FROM claims WHERE food_post_id=? AND claimer_id=?",
        (post_id, g.current_user_id)
    ).fetchone()
    if existing:
        return jsonify({"error": "You have already claimed this item."}), 409

    claim_id = str(uuid.uuid4())
    db.execute(
        "INSERT INTO claims (id,food_post_id,claimer_id) VALUES (?,?,?)",
        (claim_id, post_id, g.current_user_id)
    )
    db.execute("UPDATE food_posts SET status='claimed' WHERE id=?", (post_id,))
    db.commit()

    print(f"🔔 NOTIFICATION: Food post '{post['item_name']}' claimed by user {g.current_user_id}")

    return jsonify({
        "message": "Food item claimed successfully.",
        "claim_id": claim_id,
        "post_id": post_id
    })


@app.route("/food/<post_id>/deliver", methods=["POST"])
@business_required
def mark_delivered(post_id):
    db   = get_db()
    post = row_to_dict(db.execute("SELECT * FROM food_posts WHERE id=?", (post_id,)).fetchone())
    if not post:
        return jsonify({"error": "Food post not found."}), 404
    if post["business_id"] != g.current_user_id:
        return jsonify({"error": "You can only update your own posts."}), 403
    if post["status"] != "claimed":
        return jsonify({"error": "Only claimed posts can be marked as delivered."}), 409

    db.execute("UPDATE food_posts SET status='delivered' WHERE id=?", (post_id,))
    db.execute("UPDATE claims SET status='delivered' WHERE food_post_id=?", (post_id,))
    db.commit()

    return jsonify({"message": "Post marked as delivered.", "post_id": post_id})


# ── Claims ────────────────────────────────────────────────────────────────────

@app.route("/claims", methods=["GET"])
@login_required
def my_claims():
    db = get_db()
    rows = db.execute("""
        SELECT c.*, fp.item_name, fp.quantity, fp.expiry_date,
               fp.latitude, fp.longitude, fp.status AS food_status,
               u.name AS business_name
        FROM claims c
        JOIN food_posts fp ON c.food_post_id = fp.id
        JOIN users u ON fp.business_id = u.id
        WHERE c.claimer_id = ?
        ORDER BY c.claim_date DESC
    """, (g.current_user_id,)).fetchall()
    return jsonify({"count": len(rows), "claims": [row_to_dict(r) for r in rows]})


# ── Admin ─────────────────────────────────────────────────────────────────────

@app.route("/admin/stats", methods=["GET"])
@login_required
def admin_stats():
    db = get_db()

    totals = {
        "total_users":      db.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        "business_users":   db.execute("SELECT COUNT(*) FROM users WHERE user_type='business'").fetchone()[0],
        "ngo_users":        db.execute("SELECT COUNT(*) FROM users WHERE user_type='ngo'").fetchone()[0],
        "individual_users": db.execute("SELECT COUNT(*) FROM users WHERE user_type='individual'").fetchone()[0],
        "total_posts":      db.execute("SELECT COUNT(*) FROM food_posts").fetchone()[0],
        "available_posts":  db.execute("SELECT COUNT(*) FROM food_posts WHERE status='available'").fetchone()[0],
        "claimed_posts":    db.execute("SELECT COUNT(*) FROM food_posts WHERE status='claimed'").fetchone()[0],
        "delivered_posts":  db.execute("SELECT COUNT(*) FROM food_posts WHERE status='delivered'").fetchone()[0],
        "total_claims":     db.execute("SELECT COUNT(*) FROM claims").fetchone()[0],
    }

    recent_posts = db.execute("""
        SELECT fp.id, fp.item_name, fp.quantity, fp.status, fp.created_at, u.name AS business
        FROM food_posts fp JOIN users u ON fp.business_id=u.id
        ORDER BY fp.created_at DESC LIMIT 10
    """).fetchall()

    recent_claims = db.execute("""
        SELECT c.id, fp.item_name, u.name AS claimer, c.claim_date, c.status
        FROM claims c
        JOIN food_posts fp ON c.food_post_id=fp.id
        JOIN users u ON c.claimer_id=u.id
        ORDER BY c.claim_date DESC LIMIT 10
    """).fetchall()

    return jsonify({
        "stats": totals,
        "recent_posts":  [row_to_dict(r) for r in recent_posts],
        "recent_claims": [row_to_dict(r) for r in recent_claims],
    })


# ── Error handlers ────────────────────────────────────────────────────────────

@app.errorhandler(404)
def not_found(e):
    return jsonify({"error": "Endpoint not found.", "code": 404}), 404


@app.errorhandler(405)
def method_not_allowed(e):
    return jsonify({"error": "Method not allowed.", "code": 405}), 405


@app.errorhandler(500)
def server_error(e):
    return jsonify({"error": "Internal server error.", "code": 500}), 500


# ── Startup ───────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    init_db()
    print("🚀 FoodShare API running at http://localhost:5000")
    app.run(debug=True, port=5000)
