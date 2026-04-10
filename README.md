# 🍃 FoodShare Backend API

A fully functional REST API backend for the **FoodShare** surplus food distribution platform — built with Python Flask, JWT authentication, and SQLite.

---

## 🚀 Quick Start

### 1. Prerequisites

- Python 3.8+
- pip

### 2. Install dependencies

```bash
pip install flask PyJWT
```

> ✅ No external database required — SQLite is built into Python.

### 3. Run the server

```bash
python app.py
```

The API will be available at **http://localhost:5000**

On first run, the database is automatically created and seeded with sample data:
- 2 business accounts
- 2 NGO accounts
- 3 food posts

---

## 🔐 Authentication

All endpoints (except `/auth/register` and `/auth/login`) require a valid JWT token.

Include the token in the `Authorization` header:

```
Authorization: Bearer <your_token>
```

Tokens expire after **24 hours**.

---

## 📋 Sample Accounts (pre-seeded)

| Name               | Email                      | Password      | Type       |
|--------------------|----------------------------|---------------|------------|
| Green Bistro       | bistro@example.com         | password123   | business   |
| Sunrise Bakery     | bakery@example.com         | password123   | business   |
| City Food Bank     | foodbank@example.com       | password123   | ngo        |
| Helping Hands NGO  | helpinghands@example.com   | password123   | ngo        |

---

## 📡 API Reference

### Auth Endpoints

#### `POST /auth/register` — Register a new user
```json
{
  "name": "My Restaurant",
  "email": "me@example.com",
  "password": "mypassword",
  "user_type": "business"
}
```
`user_type` must be one of: `business`, `ngo`, `individual`

**Response (201):**
```json
{
  "message": "Registration successful.",
  "token": "<jwt>",
  "user": { "id": "...", "name": "...", "email": "...", "user_type": "business" }
}
```

---

#### `POST /auth/login` — Log in
```json
{
  "email": "bistro@example.com",
  "password": "password123"
}
```
**Response (200):**
```json
{
  "message": "Login successful.",
  "token": "<jwt>",
  "user": { ... }
}
```

---

#### `GET /auth/me` — Get current user profile *(auth required)*

**Response (200):**
```json
{
  "user": { "id": "...", "name": "...", "email": "...", "user_type": "...", "created_at": "..." }
}
```

---

### Food Post Endpoints

#### `GET /food` — List available food posts *(auth required)*

Optional query parameters:
| Param       | Description                              | Example         |
|-------------|------------------------------------------|-----------------|
| `status`    | Filter by status (default: `available`)  | `?status=claimed` |
| `lat`       | Your latitude for distance sorting       | `?lat=12.97`    |
| `lon`       | Your longitude                           | `?lon=77.59`    |
| `radius_km` | Only return items within this radius     | `?radius_km=5`  |

**Response (200):**
```json
{
  "count": 3,
  "posts": [
    {
      "id": "...",
      "item_name": "Vegetable Curry",
      "quantity": "10 portions",
      "expiry_date": "2025-12-31",
      "latitude": 12.9716,
      "longitude": 77.5946,
      "status": "available",
      "business_name": "Green Bistro",
      "distance_km": 0.5
    }
  ]
}
```

---

#### `POST /food` — Create a food post *(business only)*

```json
{
  "item_name": "Pasta Primavera",
  "quantity": "8 portions",
  "expiry_date": "2025-12-31",
  "latitude": 12.9716,
  "longitude": 77.5946,
  "description": "Vegetarian, freshly made",
  "image_url": "https://example.com/image.jpg"
}
```

**Response (201):**
```json
{
  "message": "Food post created.",
  "post": { "id": "...", "item_name": "...", "status": "available", ... }
}
```

---

#### `GET /food/<id>` — Get a single food post *(auth required)*

**Response (200):**
```json
{
  "post": { "id": "...", "item_name": "...", "business_name": "...", ... }
}
```

---

#### `POST /food/<id>/claim` — Claim a food item *(NGO or individual only)*

**Response (200):**
```json
{
  "message": "Food item claimed successfully.",
  "claim_id": "...",
  "post_id": "..."
}
```

---

#### `POST /food/<id>/deliver` — Mark as delivered *(business only, must own the post)*

**Response (200):**
```json
{
  "message": "Post marked as delivered.",
  "post_id": "..."
}
```

---

### Claims

#### `GET /claims` — View my claims *(auth required)*

Returns all claims made by the currently logged-in user.

---

### Admin

#### `GET /admin/stats` — Platform statistics *(auth required)*

**Response (200):**
```json
{
  "stats": {
    "total_users": 5,
    "business_users": 2,
    "ngo_users": 2,
    "individual_users": 1,
    "total_posts": 4,
    "available_posts": 3,
    "claimed_posts": 0,
    "delivered_posts": 1,
    "total_claims": 1
  },
  "recent_posts": [...],
  "recent_claims": [...]
}
```

---

## 🛡️ Security & Rules

| Action           | Who can do it          |
|------------------|------------------------|
| Register / Login | Anyone                 |
| Post food        | `business` only        |
| Claim food       | `ngo` or `individual`  |
| Mark delivered   | `business` (own post)  |
| View food list   | Any logged-in user     |
| Admin stats      | Any logged-in user     |

- ❌ No token → **401 Unauthorized**
- ❌ Wrong user type → **403 Forbidden**
- Passwords are hashed with **PBKDF2-HMAC-SHA256** (260,000 iterations + random salt)
- JWT tokens expire after **24 hours**

---

## 🗄️ Database Schema

```
users
  id, name, email, password, user_type, created_at

food_posts
  id, business_id→users, item_name, quantity, expiry_date,
  latitude, longitude, image_url, description, status, created_at

claims
  id, food_post_id→food_posts, claimer_id→users, claim_date, status
```

---

## 🧪 cURL Examples

```bash
# Login
TOKEN=$(curl -s -X POST http://localhost:5000/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"bistro@example.com","password":"password123"}' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['token'])")

# List food near Bengaluru
curl "http://localhost:5000/food?lat=12.97&lon=77.59&radius_km=5" \
  -H "Authorization: Bearer $TOKEN"

# Post food (as a business)
curl -X POST http://localhost:5000/food \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"item_name":"Biryani","quantity":"20 portions","expiry_date":"2025-12-31","latitude":12.9716,"longitude":77.5946}'
```

---

## 🌐 Frontend Integration Notes

- On **401**, redirect the user to your login page
- On **403**, show "You don't have permission" message
- Store the JWT in `localStorage` or `sessionStorage`
- Send the token with every request in the `Authorization: Bearer <token>` header
- The `/food` endpoint supports geo-filtering — pass the user's browser location for nearby results

---

## ⚙️ Environment Variables

| Variable     | Default                           | Description              |
|--------------|-----------------------------------|--------------------------|
| `SECRET_KEY` | `foodshare-dev-secret-...`        | JWT signing secret       |
| `DB_PATH`    | `foodshare.db`                    | SQLite database file path |

```bash
SECRET_KEY=my-secure-secret DB_PATH=/data/foodshare.db python app.py
```

---

## 📁 Project Structure

```
foodshare-backend/
├── app.py            ← Main Flask application
├── requirements.txt  ← Python dependencies
├── foodshare.db      ← SQLite database (auto-created)
└── README.md         ← This file
```
