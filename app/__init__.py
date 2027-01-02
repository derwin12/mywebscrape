import logging
import os
import re
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from dotenv import load_dotenv
from flask import (
    Flask,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from flask_httpauth import HTTPBasicAuth
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import DateTime, Float, and_, case, cast, desc, exc, func, or_
from sqlalchemy.orm import contains_eager
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__, instance_relative_config=True, static_folder="static")
logging.basicConfig(
    filename="app.log",
    level=logging.WARN,
    format="%(asctime)s %(levelname)s %(name)s %(threadName)s : %(message)s",
)


auth = HTTPBasicAuth()
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///sequences.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)
migrate = Migrate(app, db, render_as_batch=True)

STRING_FAIL = "fail"
STRING_SUCCESS = "success"
SITE_URL = "https://xlights.info"
# Large enough that song searches fit on one page, where the table's own filter and
# sorting cover every result.
SEARCH_PAGE_SIZE = 250
# Resellers that mostly repeat other vendors' catalogs. Searchable, but kept off the
# latest sequences list on the main page.
NOT_IN_LATEST = ["EZRGB"]
# Orders a visitor can choose from, besides best match.
SORTS = ("newest", "price", "price-desc", "name")
# Cookie set by static/stores.js: vendor ids the visitor has hidden, joined by dots.
HIDDEN_STORES_COOKIE = "hidden_stores"
# Cookie "previous.latest": when this visitor's previous visit ended and when they last
# loaded the main page, as Unix times. A gap longer than VISIT_GAP starts a new visit.
VISIT_COOKIE = "visit"
VISIT_GAP = 4 * 60 * 60
# Sequences first seen this recently are marked NEW for everyone.
NEW_FOR = timedelta(days=3)

load_dotenv()  # take environment variables from .env.
PASSWORD = os.getenv("PASSWORD", "Missing admin password")

users = {
    "admin": generate_password_hash(PASSWORD),
}


class Vendor(db.Model):  # type: ignore
    id = db.Column(db.Integer, autoincrement=True, primary_key=True)
    name = db.Column(db.String(120), unique=True, index=True, nullable=False)
    urls = db.relationship("BaseUrl", backref="vendor", lazy=True)
    sequences = db.relationship("Sequence", backref="vendor", lazy=True)
    time_created = db.Column(DateTime(timezone=False), server_default=func.now())
    time_updated = db.Column(
        DateTime(timezone=False), server_default=func.now(), onupdate=func.now()
    )
    sequence_count = db.Column(db.Integer, nullable=True)

    def __repr__(self):
        return f"<Vendor {self.name}>"


class BaseUrl(db.Model):  # type: ignore
    __table_name__ = "Base__Url"
    id = db.Column(db.Integer, autoincrement=True, primary_key=True)
    url = db.Column(db.String, nullable=False, unique=True)
    vendor_id = db.Column(db.Integer, db.ForeignKey("vendor.id"), nullable=False)
    time_created = db.Column(DateTime(timezone=False), server_default=func.now())
    time_updated = db.Column(
        DateTime(timezone=False), server_default=func.now(), onupdate=func.now()
    )

    def __repr__(self):
        return f"<BaseUrl {self.url}>"


class Sequence(db.Model):  # type: ignore
    id = db.Column(db.Integer, autoincrement=True, primary_key=True)
    name = db.Column(db.String, nullable=False, index=True)
    link = db.Column(db.String, nullable=False, unique=True)
    vendor_id = db.Column(db.Integer, db.ForeignKey("vendor.id"), nullable=False)
    price = db.Column(db.String, nullable=True)
    time_created = db.Column(DateTime(timezone=False), server_default=func.now())
    time_updated = db.Column(
        DateTime(timezone=False), server_default=func.now(), onupdate=func.now()
    )
    time_price_changed = db.Column(DateTime(timezone=False), server_default=func.now())

    __table_args__ = (
        db.UniqueConstraint("vendor_id", "name", "link", name="sequence_seq_store_idx"),
    )
    #  CREATE UNIQUE INDEX "sequence_seq_store_id" ON "sequence" ( "vendor_id",  "name",  "link")

    def __repr__(self):
        return f"<Sequence() {self.name} {self.link}>"


@app.route('/ads.txt')
def ads_txt():
#return send_from_directory(app.static_folder, 'ads.txt', mimetype='text/plain')
    content = "google.com, pub-6224595170249241, DIRECT, f08c47fec0942fa0\n"
    return content, 200, {'Content-Type': 'text/plain'}

def hidden_stores():
    """Vendors this visitor has chosen to hide."""
    ids = request.cookies.get(HIDDEN_STORES_COOKIE, "").split(".")
    ids = {int(i) for i in ids if i.isascii() and i.isdigit() and len(i) < 10}
    if not ids:
        return []
    return Vendor.query.filter(Vendor.id.in_(ids)).order_by(func.lower(Vendor.name)).all()


def read_time(text):
    """A Unix time from a cookie or URL, or 0 when it is missing or malformed."""
    text = text or ""
    return int(text) if re.fullmatch(r"[0-9]{1,10}", text) else 0


def previous_visit():
    """When this visitor's previous visit ended, or 0 if this is their first."""
    previous, _, latest = request.cookies.get(VISIT_COOKIE, "").partition(".")
    previous, latest = read_time(previous), read_time(latest)
    return latest if datetime.now().timestamp() - latest > VISIT_GAP else previous


def badge_since(since):
    """Sequences first seen after this are marked NEW.

    Covers the last few days, or back to the previous visit if that was longer ago.
    """
    recent = datetime.utcnow() - NEW_FOR
    return min(recent, datetime.utcfromtimestamp(since)) if since else recent


def added_since(since):
    """Filters for sequences first seen after a Unix time.

    Uses time_created, not id: a replaced listing gets a new id but keeps its date.
    """
    return [
        Sequence.time_created > datetime.utcfromtimestamp(since),
        Vendor.name.notin_(NOT_IN_LATEST),
    ]


@app.route("/")
def index():
    app.logger.info("Top 50")
    hidden = hidden_stores()
    since = previous_visit()
    new_count = 0
    if since:
        new_count = (
            Sequence.query.join(Vendor)
            .filter(*added_since(since), Vendor.id.notin_([v.id for v in hidden]))
            .count()
        )
    newest_50_sequences = (
        Sequence.query.join(Vendor)
        .options(contains_eager(Sequence.vendor))
        .filter(Vendor.name.notin_(NOT_IN_LATEST))
        .filter(Vendor.id.notin_([v.id for v in hidden]))
        .order_by(desc(Sequence.time_created))
        .limit(50)
    )
    vendor_count = Vendor.query.count()
    sequence_count = Sequence.query.count()

    page = render_template(
        "mainpage.html",
        tabtitle="50 Latest Sequences",
        canonical=SITE_URL + "/",
        sequences=newest_50_sequences.all(),
        filters={},
        since=since,
        new_since=badge_since(since),
        new_count=new_count,
        hidden=hidden,
        stores=db.session.query(Vendor.id, Vendor.name, func.count(Sequence.id))
        .join(Sequence)
        .filter(Vendor.name.notin_(NOT_IN_LATEST))
        .group_by(Vendor.id)
        .order_by(func.lower(Vendor.name))
        .all(),
        vendor_count=vendor_count,
        sequence_count=sequence_count,
    )
    response = make_response(page)
    response.set_cookie(
        VISIT_COOKIE,
        f"{since}.{int(datetime.now().timestamp())}",
        max_age=60 * 60 * 24 * 365,
        httponly=True,
        samesite="Lax",
    )
    return response


@app.route("/vendors")
@auth.login_required
def vendors():
    v = Vendor.query.all()
    return render_template("vendors.html", vendors=v)


@app.route("/register-vendor", methods=["POST"])
@auth.login_required
def register_vendor():
    form = request.form
    vendor = Vendor(name=form["name"])
    app.logger.info("Adding vendor: {%s}", vendor)
    db.session.add(vendor)
    try:
        session_commit()
        return f"{vendor.name} successfully added vendor."
    except exc.IntegrityError:
        db.session.rollback()
        return "Error"


@app.route("/urls", methods=["GET", "POST"])
@auth.login_required
def register_url():
    if request.method == "POST":
        form = request.form
        if form["url"] and form["vendor_id"]:
            baseurl = BaseUrl(url=form["url"], vendor_id=form["vendor_id"])
            db.session.add(baseurl)
            session_commit()
            return f"{baseurl.url} successfully created."
        else:
            return "Missing values."
    else:
        v = Vendor.query.order_by(Vendor.name)
        u = (
            BaseUrl.query.join(Vendor)
            .add_columns(Vendor.name.label("vendor_name"))
            .order_by(Vendor.name, BaseUrl.url)
            .all()
        )
    return render_template("urls.html", vendors=v, baseurls=u)


@app.route("/search", methods=["GET", "POST"])
def sequence():
    # Old cached pages still POST the form; send them to the linkable URL.
    if request.method == "POST":
        return redirect(
            url_for(
                "sequence",
                query=request.form.get("search_string", "").strip(),
                type=request.form.get("search_type", "all"),
            )
        )

    search_string = request.args.get("query", "").strip()
    search_type = request.args.get("type", "all")
    if search_type not in ("free", "paid"):
        search_type = "all"
    moving = bool(request.args.get("moving"))
    sort = request.args.get("sort", "")
    # Without search words, newest first is already the default order.
    if sort not in SORTS or (sort == "newest" and not search_string):
        sort = ""
    since = read_time(request.args.get("new"))
    page = max(request.args.get("page", 1, type=int), 1)
    show_hidden = request.args.get("hidden") == "show"
    # URL parameters that reproduce this search; links change one at a time.
    filters = {
        "query": search_string or None,
        "type": search_type if search_type != "all" else None,
        "moving": 1 if moving else None,
        "sort": sort or None,
        "new": since or None,
        "hidden": "show" if show_hidden else None,
    }

    # A blank search is only useful for browsing with a filter or sort order.
    if not (search_string or search_type != "all" or moving or sort or since):
        return redirect(url_for("index"))

    print("Search: {%s} {%s}" % (search_string, search_type))
    app.logger.info("Search: {%s} {%s}", search_string, search_type)

    named_vendor = Vendor.query.filter(
        func.lower(Vendor.name) == search_string.lower()
    ).first()
    results = Sequence.query.join(Vendor).filter(
        *search_filters(search_string, named_vendor is not None)
    )
    # These match parse_price: unknown prices are neither free nor paid.
    says_free = Sequence.price.ilike("%free%")
    has_amount = Sequence.price.op("GLOB")("*[0-9]*")
    amount = cast(
        func.ltrim(func.replace(Sequence.price, ",", ""), "AU$£€ "), Float
    )
    if search_type == "free":
        results = results.filter(or_(says_free, and_(has_amount, amount == 0)))
    elif search_type == "paid":
        results = results.filter(~says_free, has_amount, amount != 0)
    if moving:
        results = results.filter(Sequence.name.ilike("%moving head%"))
    if since:
        results = results.filter(*added_since(since))

    # Every store with a match, including hidden ones, for the store checklist.
    stores = (
        results.with_entities(Vendor.id, Vendor.name, func.count(Sequence.id))
        .group_by(Vendor.id)
        .order_by(func.lower(Vendor.name))
        .all()
    )
    hidden = hidden_stores()
    # Searching for a store by name shows it even when it is hidden.
    skip_ids = {v.id for v in hidden if v is not named_vendor}
    if show_hidden:
        skip_ids = set()
    hidden_count = sum(count for id_, _, count in stores if id_ in skip_ids)
    results = results.filter(Vendor.id.notin_(skip_ids)).options(
        contains_eager(Sequence.vendor)
    )

    sort_price = case((says_free, 0.0), (has_amount, amount))
    order = {
        # Exact phrase matches first.
        "": [case((Sequence.name.contains(search_string, autoescape=True), 0), else_=1)],
        "newest": [],
        # Unknown prices last, whichever way the prices run.
        "price": [sort_price.is_(None), sort_price],
        "price-desc": [sort_price.is_(None), desc(sort_price)],
        "name": [func.lower(func.ltrim(Sequence.name))],
    }[sort]
    results = results.order_by(
        *order, desc(Sequence.time_created), desc(Sequence.id)
    ).paginate(page=page, per_page=SEARCH_PAGE_SIZE, error_out=False)

    vendor_count = Vendor.query.count()
    sequence_count = Sequence.query.count()

    return render_template(
        "sequence.html",
        tabtitle=f"Sequence Search ({ describe_search(filters) })",
        sequences=results.items,
        results=results,
        stores=stores,
        hidden=hidden,
        hidden_count=hidden_count,
        show_hidden=show_hidden,
        named_vendor=named_vendor,
        vendor_count=vendor_count,
        sequence_count=sequence_count,
        new_since=badge_since(since or previous_visit()),
        search_string=search_string,
        search_type=search_type,
        filters=filters,
        canonical=SITE_URL
        + url_for(
            "sequence",
            **{**filters, "hidden": None, "page": page if page > 1 else None},
        ),
    )


def describe_search(filters):
    if filters["query"]:
        return filters["query"]
    parts = ["new" if filters["new"] else None, filters["type"], "moving heads" if filters["moving"] else None]
    return " ".join(part for part in parts if part) or "all"


def search_filters(search_string, is_vendor_name):
    """Every word must appear in the sequence or vendor name, in any order."""
    # Keep vendor names whole, otherwise "OG Sequences" also matches any
    # "...dog..." title from every vendor with "Sequences" in its name.
    terms = [search_string] if is_vendor_name else search_string.split()
    return [
        or_(
            Sequence.name.contains(term, autoescape=True),
            Vendor.name.contains(term, autoescape=True),
        )
        for term in terms
    ]


@app.route("/vendor-list", methods=["GET"])
def vendor_list():
    app.logger.info("Vendor List")
    vendorquery = Vendor.query.order_by(Vendor.name).all()

    # This extra logic is needed because some vendors don't have urls in the database.
    vendorlist = []
    for v in vendorquery:
        try:
            url = f"https://{urlsplit(v.urls[0].url).netloc}"
        except IndexError:
            url = ""

        name = v.name
        sequence_count = v.sequence_count
        lastsequence = Sequence.query.with_entities(func.max(func.DATE(Sequence.time_created))).filter(Sequence.vendor_id == v.id).scalar()
        vendorlist.append({"name": name, "url": url, "sequence_count": sequence_count, "lastsequence": lastsequence})

    return render_template(
        "vendor_list.html",
        tabtitle="Vendor List",
        vendors=vendorlist,
        canonical=SITE_URL + url_for("vendor_list"),
    )


@app.route("/sitemap.xml")
def sitemap():
    paths = [url_for("index"), url_for("vendor_list")]
    paths += [
        url_for("sequence", query=vendor.name)
        for vendor in Vendor.query.order_by(Vendor.name)
    ]
    xml = render_template("sitemap.xml", urls=[SITE_URL + path for path in paths])
    return xml, 200, {"Content-Type": "application/xml"}


@app.route("/robots.txt")
def static_from_root():
    return send_from_directory(app.static_folder, request.path[1:])


@auth.verify_password
def verify_password(username, password):
    if username in users and check_password_hash(users.get(username, ""), password):
        return username


app.config.from_object("config")


def session_commit():
    try:
        db.session.commit()
        return jsonify(meta=STRING_SUCCESS)
    except exc.IntegrityError:
        print("IntegrityError while adding new user")
        db.session.rollback()
        return jsonify(meta=STRING_FAIL)


def parse_price(price):
    """Split a stored price into (currency symbol, amount).

    The amount is 0 for free sequences and None when the price is unknown.
    """
    price = price or ""
    if "free" in price.lower():
        return "$", 0.0
    match = re.search(r"(AU\$|[$£€])?\s*(\d[\d,]*(?:\.\d+)?)", price)
    if not match:
        return "$", None
    return match[1] or "$", float(match[2].replace(",", ""))


@app.template_filter("price")
def format_price(price):
    symbol, amount = parse_price(price)
    if amount is None:
        return "Unknown"
    return f"{symbol}{amount:,.2f}" if amount else "Free"


@app.template_filter("price_sort")
def price_sort(price):
    """Numeric value for sorting the price column; unknown prices sort first."""
    amount = parse_price(price)[1]
    return -1 if amount is None else amount


if __name__ == "__main__":
    print("Creating database")
    db.create_all()
    app.run(port=5000)
