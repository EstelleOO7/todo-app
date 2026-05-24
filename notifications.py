import os
import json
import logging
from datetime import date, timedelta

from pywebpush import webpush, WebPushException
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

logger = logging.getLogger(__name__)

VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", "")
VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY", "")
VAPID_CLAIMS_EMAIL = os.environ.get("VAPID_CLAIMS_EMAIL", "mailto:admin@taskflow.app")

_scheduler = None


def send_push(subscription_info: dict, title: str, body: str, url: str = "/"):
    """Send a single Web Push notification to a subscription."""
    try:
        payload = json.dumps({
            "title": title,
            "body": body,
            "url": url,
            "icon": "/static/icons/icon-192.png",
            "badge": "/static/icons/icon-192.png",
        })
        webpush(
            subscription_info=subscription_info,
            data=payload,
            vapid_private_key=VAPID_PRIVATE_KEY,
            vapid_claims={"sub": VAPID_CLAIMS_EMAIL},
        )
        return True
    except WebPushException as e:
        logger.warning(f"Push failed: {e}")
        return False
    except Exception as e:
        logger.error(f"Push error: {e}")
        return False


def broadcast_push(app, title: str, body: str, url: str = "/"):
    """Send a push notification to all subscriptions."""
    from models import PushSubscription
    with app.app_context():
        subs = PushSubscription.query.all()
        dead = []
        for sub in subs:
            ok = send_push(sub.to_dict(), title, body, url)
            if not ok:
                dead.append(sub.id)

        # Remove dead subscriptions
        if dead:
            from database import db
            PushSubscription.query.filter(PushSubscription.id.in_(dead)).delete(synchronize_session=False)
            db.session.commit()


def check_and_notify(app):
    """
    Scheduled job: check for tasks due today, tomorrow, and overdue.
    Runs every hour via APScheduler.
    """
    from models import Todo
    with app.app_context():
        from database import db
        today = date.today()
        tomorrow = today + timedelta(days=1)

        # Overdue tasks
        overdue = Todo.query.filter(
            Todo.completed == False,
            Todo.due_date != None,
            Todo.due_date < today,
        ).all()
        if overdue:
            count = len(overdue)
            titles = ", ".join(t.title for t in overdue[:3])
            suffix = f" +{count - 3} more" if count > 3 else ""
            broadcast_push(
                app,
                title=f"⚠️ {count} Overdue Task{'s' if count > 1 else ''}",
                body=f"{titles}{suffix}",
            )

        # Due today (only notify at 8am-ish; scheduler runs hourly)
        import datetime
        now_hour = datetime.datetime.now().hour
        if 7 <= now_hour <= 9:
            due_today = Todo.query.filter(
                Todo.completed == False,
                Todo.due_date == today,
            ).all()
            if due_today:
                count = len(due_today)
                titles = ", ".join(t.title for t in due_today[:3])
                suffix = f" +{count - 3} more" if count > 3 else ""
                broadcast_push(
                    app,
                    title=f"📅 {count} Task{'s' if count > 1 else ''} Due Today",
                    body=f"{titles}{suffix}",
                )

            # Due tomorrow (remind day-before in morning)
            due_tomorrow = Todo.query.filter(
                Todo.completed == False,
                Todo.due_date == tomorrow,
            ).all()
            if due_tomorrow:
                count = len(due_tomorrow)
                titles = ", ".join(t.title for t in due_tomorrow[:3])
                suffix = f" +{count - 3} more" if count > 3 else ""
                broadcast_push(
                    app,
                    title=f"🔔 {count} Task{'s' if count > 1 else ''} Due Tomorrow",
                    body=f"{titles}{suffix}",
                )


def init_scheduler(app):
    """Initialize and start the background scheduler."""
    global _scheduler
    if _scheduler is not None:
        return  # Already running

    _scheduler = BackgroundScheduler(daemon=True)
    # Run the notification check every hour
    _scheduler.add_job(
        func=check_and_notify,
        trigger=CronTrigger(minute=0),  # top of every hour
        args=[app],
        id="notify_check",
        replace_existing=True,
        misfire_grace_time=300,
    )
    _scheduler.start()
    logger.info("Notification scheduler started.")
    return _scheduler
