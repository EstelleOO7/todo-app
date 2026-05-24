import os
import json
from datetime import datetime, date
from flask import Flask, render_template, request, jsonify
from database import db, init_db
from models import Todo, PushSubscription

app = Flask(__name__)

# ── Configuration ────────────────────────────────────────────────────────────
IS_PRODUCTION = os.environ.get("FLASK_ENV") == "production"
IS_VERCEL = os.environ.get("VERCEL") == "1"  # Vercel sets this automatically
BASE_DIR = os.path.abspath(os.path.dirname(__file__))

# Database: prefer DATABASE_URL env var (PostgreSQL on Supabase/Render),
# On Vercel (serverless) SQLite must use /tmp (the only writable dir),
# fall back to local SQLite for development.
if os.environ.get("DATABASE_URL"):
    database_url = os.environ.get("DATABASE_URL")
elif IS_VERCEL:
    # /tmp is the only writable path on Vercel serverless
    database_url = "sqlite:////tmp/todos.db"
else:
    database_url = f"sqlite:///{os.path.join(BASE_DIR, 'todos.db')}"
# Render sets postgres:// but SQLAlchemy needs postgresql://
if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql://", 1)

app.config["SQLALCHEMY_DATABASE_URI"] = database_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-in-production")

# VAPID keys (for push notifications)
VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY", "")

# ── Init DB ──────────────────────────────────────────────────────────────────
init_db(app)

# ── Start notification scheduler ─────────────────────────────────────────────
# APScheduler uses background threads — incompatible with Vercel (serverless).
# On Vercel, notifications are triggered by the /cron/notify HTTP endpoint
# (called by Vercel Cron Jobs). On traditional servers, the scheduler runs.
if not IS_VERCEL and (not app.debug or os.environ.get("WERKZEUG_RUN_MAIN") == "true"):
    try:
        from notifications import init_scheduler
        init_scheduler(app)
    except Exception as e:
        app.logger.warning(f"Scheduler not started: {e}")

# ═══════════════════════════════════════════════════════════════════════════════
# MAIN PAGE
# ═══════════════════════════════════════════════════════════════════════════════

@app.route("/")
def index():
    search = request.args.get("search", "").strip()
    status = request.args.get("status", "all")
    priority_filter = request.args.get("priority", "all")
    category_filter = request.args.get("category", "all")
    sort_by = request.args.get("sort", "created_at")

    query = Todo.query

    if search:
        query = query.filter(
            db.or_(
                Todo.title.ilike(f"%{search}%"),
                Todo.description.ilike(f"%{search}%"),
            )
        )
    if status == "active":
        query = query.filter(Todo.completed == False)
    elif status == "completed":
        query = query.filter(Todo.completed == True)
    if priority_filter != "all":
        query = query.filter(Todo.priority == priority_filter)
    if category_filter != "all":
        query = query.filter(Todo.category == category_filter)

    priority_order = db.case(
        (Todo.priority == "high", 1),
        (Todo.priority == "medium", 2),
        (Todo.priority == "low", 3),
        else_=4,
    )
    if sort_by == "due_date":
        query = query.order_by(db.nullslast(Todo.due_date.asc()))
    elif sort_by == "priority":
        query = query.order_by(priority_order)
    else:
        query = query.order_by(Todo.created_at.desc())

    todos = query.all()

    total = Todo.query.count()
    completed_count = Todo.query.filter(Todo.completed == True).count()
    active_count = total - completed_count
    today = date.today()
    overdue_count = Todo.query.filter(
        Todo.completed == False,
        Todo.due_date != None,
        Todo.due_date < today,
    ).count()

    categories = db.session.query(Todo.category).distinct().all()
    categories = sorted(set(c[0] for c in categories if c[0]))

    return render_template(
        "index.html",
        todos=todos,
        today=today,
        search=search,
        status=status,
        priority_filter=priority_filter,
        category_filter=category_filter,
        sort_by=sort_by,
        categories=categories,
        vapid_public_key=VAPID_PUBLIC_KEY,
        stats={
            "total": total,
            "completed": completed_count,
            "active": active_count,
            "overdue": overdue_count,
        },
    )


# ═══════════════════════════════════════════════════════════════════════════════
# TODO CRUD ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════

@app.route("/todos", methods=["POST"])
def create_todo():
    data = request.json
    if not data or not data.get("title", "").strip():
        return jsonify({"error": "Title is required"}), 400

    due_date = None
    if data.get("due_date"):
        try:
            due_date = datetime.strptime(data["due_date"], "%Y-%m-%d").date()
        except ValueError:
            return jsonify({"error": "Invalid date format"}), 400

    todo = Todo(
        title=data["title"].strip(),
        description=data.get("description", "").strip(),
        priority=data.get("priority", "medium"),
        category=data.get("category", "General").strip() or "General",
        due_date=due_date,
    )
    db.session.add(todo)
    db.session.commit()

    # Immediate push notification if task has a due date
    if due_date and VAPID_PUBLIC_KEY:
        try:
            from notifications import broadcast_push
            from datetime import date as d
            today = d.today()
            if due_date == today:
                broadcast_push(app, f"📌 New Task Due Today", todo.title)
            elif due_date > today:
                broadcast_push(app, f"📌 New Task Added", f"{todo.title} — due {due_date.strftime('%b %d')}")
        except Exception as e:
            app.logger.warning(f"Immediate push failed: {e}")

    return jsonify(todo.to_dict()), 201


@app.route("/todos/<int:todo_id>", methods=["PUT"])
def update_todo(todo_id):
    todo = Todo.query.get_or_404(todo_id)
    data = request.json

    if "title" in data:
        if not data["title"].strip():
            return jsonify({"error": "Title cannot be empty"}), 400
        todo.title = data["title"].strip()
    if "description" in data:
        todo.description = data["description"].strip()
    if "priority" in data:
        todo.priority = data["priority"]
    if "category" in data:
        todo.category = data["category"].strip() or "General"
    if "due_date" in data:
        if data["due_date"]:
            try:
                todo.due_date = datetime.strptime(data["due_date"], "%Y-%m-%d").date()
            except ValueError:
                return jsonify({"error": "Invalid date format"}), 400
        else:
            todo.due_date = None

    db.session.commit()
    return jsonify(todo.to_dict())


@app.route("/todos/<int:todo_id>/toggle", methods=["PATCH"])
def toggle_todo(todo_id):
    todo = Todo.query.get_or_404(todo_id)
    todo.completed = not todo.completed
    db.session.commit()
    return jsonify(todo.to_dict())


@app.route("/todos/<int:todo_id>", methods=["DELETE"])
def delete_todo(todo_id):
    todo = Todo.query.get_or_404(todo_id)
    db.session.delete(todo)
    db.session.commit()
    return jsonify({"message": "Todo deleted"})


@app.route("/todos/clear-completed", methods=["DELETE"])
def clear_completed():
    count = Todo.query.filter(Todo.completed == True).delete()
    db.session.commit()
    return jsonify({"message": f"Cleared {count} completed todos"})


# ═══════════════════════════════════════════════════════════════════════════════
# PUSH NOTIFICATION ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════

@app.route("/push/vapid-public-key")
def vapid_public_key():
    return jsonify({"publicKey": VAPID_PUBLIC_KEY})


@app.route("/push/subscribe", methods=["POST"])
def push_subscribe():
    data = request.json
    if not data:
        return jsonify({"error": "No data"}), 400

    endpoint = data.get("endpoint")
    keys = data.get("keys", {})
    p256dh = keys.get("p256dh")
    auth = keys.get("auth")

    if not all([endpoint, p256dh, auth]):
        return jsonify({"error": "Missing subscription fields"}), 400

    # Upsert: update if endpoint exists, insert otherwise
    sub = PushSubscription.query.filter_by(endpoint=endpoint).first()
    if sub:
        sub.p256dh = p256dh
        sub.auth = auth
    else:
        sub = PushSubscription(endpoint=endpoint, p256dh=p256dh, auth=auth)
        db.session.add(sub)

    db.session.commit()
    return jsonify({"message": "Subscribed"}), 201


@app.route("/push/unsubscribe", methods=["DELETE"])
def push_unsubscribe():
    data = request.json
    endpoint = data.get("endpoint") if data else None
    if endpoint:
        PushSubscription.query.filter_by(endpoint=endpoint).delete()
        db.session.commit()
    return jsonify({"message": "Unsubscribed"})


@app.route("/push/test", methods=["POST"])
def push_test():
    """Send a test notification to all subscribers."""
    if not VAPID_PUBLIC_KEY:
        return jsonify({"error": "Push not configured"}), 503
    try:
        from notifications import broadcast_push
        broadcast_push(app, "\u2726 TaskFlow", "Push notifications are working! \U0001f389")
        return jsonify({"message": "Test notification sent"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ═══════════════════════════════════════════════════════════════════════════════
# VERCEL CRON ENDPOINT (replaces APScheduler on serverless)
# Configure in vercel.json crons to call POST /cron/notify every hour
# ═══════════════════════════════════════════════════════════════════════════════

@app.route("/cron/notify", methods=["GET", "POST"])
def cron_notify():
    """Called by Vercel Cron Jobs (or any scheduler) to send due-task notifications."""
    # Basic security: require a secret token to prevent public abuse
    cron_secret = os.environ.get("CRON_SECRET", "")
    auth_header = request.headers.get("Authorization", "")
    token_param = request.args.get("token", "")

    if cron_secret and auth_header != f"Bearer {cron_secret}" and token_param != cron_secret:
        return jsonify({"error": "Unauthorized"}), 401

    try:
        from notifications import check_and_notify
        check_and_notify(app)
        return jsonify({"message": "Notifications checked and sent"})
    except Exception as e:
        app.logger.error(f"Cron notify error: {e}")
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(debug=not IS_PRODUCTION, host="0.0.0.0", port=port)
