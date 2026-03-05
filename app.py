from flask import Flask, render_template, request, jsonify
from apscheduler.schedulers.background import BackgroundScheduler
import database
import scraper
import logging

log = logging.getLogger(__name__)
app = Flask(__name__)


def scheduled_scrape():
    try:
        scraper.run_scrape()
    except Exception as e:
        log.error(f"Geplande scrape mislukt: {e}")


# Dagelijkse scrape om 06:00
scheduler = BackgroundScheduler()
scheduler.add_job(scheduled_scrape, "cron", hour=6, minute=0)
scheduler.start()


@app.route("/")
def index():
    min_discount = int(request.args.get("min_discount", 0))
    category = request.args.get("category", "")
    sort = request.args.get("sort", "discount")

    deals = database.get_latest_deals(
        limit=200,
        min_discount=min_discount,
        category=category or None,
    )

    if sort == "price_asc":
        deals.sort(key=lambda x: x["sale_price"])
    elif sort == "price_desc":
        deals.sort(key=lambda x: x["sale_price"], reverse=True)
    # standaard: discount DESC (al gesorteerd door query)

    categories = database.get_categories()
    last_scrape = database.get_last_scrape_time()

    return render_template(
        "index.html",
        deals=deals,
        categories=categories,
        last_scrape=last_scrape,
        min_discount=min_discount,
        selected_category=category,
        sort=sort,
    )


@app.route("/scrape", methods=["POST"])
def trigger_scrape():
    """Handmatig een scrape starten via de UI."""
    import threading
    threading.Thread(target=scheduled_scrape, daemon=True).start()
    return jsonify({"status": "gestart"})


@app.route("/api/deals")
def api_deals():
    min_discount = int(request.args.get("min_discount", 0))
    category = request.args.get("category", "")
    deals = database.get_latest_deals(limit=500, min_discount=min_discount, category=category or None)
    return jsonify(deals)


if __name__ == "__main__":
    database.init_db()
    app.run(debug=True, port=5050, use_reloader=False)
