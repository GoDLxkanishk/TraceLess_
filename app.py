import os
import re
import secrets
from datetime import date, datetime, timedelta
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, flash, session, g, abort
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

import pymysql
from pymysql.cursors import DictCursor

try:  # optional: load MYSQL_* settings from a .env file
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
os.makedirs(INSTANCE_DIR, exist_ok=True)
PROFILE_UPLOAD_DIR = os.path.join(BASE_DIR, "static", "uploads", "profiles")
ALLOWED_PROFILE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
os.makedirs(PROFILE_UPLOAD_DIR, exist_ok=True)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-only-change-this-wordly-secret")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"


MYSQL_CONFIG = {
    "host": os.environ.get("MYSQL_HOST", "localhost"),
    "port": int(os.environ.get("MYSQL_PORT", "3306")),
    "user": os.environ.get("MYSQL_USER", "root"),
    "password": os.environ.get("MYSQL_PASSWORD", ""),
    "charset": "utf8mb4",
}
MYSQL_DATABASE = os.environ.get("MYSQL_DATABASE", "wordly")

IntegrityError = pymysql.err.IntegrityError


class Row(dict):
    """Dict row that also supports row[0] indexing (like sqlite3.Row)."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class RowCursor(DictCursor):
    dict_type = Row


class Database:
    """Thin wrapper so the rest of the app can call db.execute(sql, params)."""

    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql, params=()):
        cur = self.conn.cursor()
        cur.execute(sql.replace("?", "%s"), params)
        return cur

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        self.conn.close()


def connect_db(with_database=True):
    config = dict(MYSQL_CONFIG)
    if with_database:
        config["database"] = MYSQL_DATABASE
    return Database(pymysql.connect(cursorclass=RowCursor, **config))


def get_db():
    if "db" not in g:
        g.db = connect_db()
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


SCHEMA = [
    """CREATE TABLE IF NOT EXISTS users (
        id INT AUTO_INCREMENT PRIMARY KEY,
        full_name VARCHAR(80) NOT NULL,
        email VARCHAR(255) NOT NULL UNIQUE,
        password_hash VARCHAR(255) NOT NULL,
        bio VARCHAR(255) NOT NULL DEFAULT '',
        profile_image VARCHAR(255) NOT NULL DEFAULT '',
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""",
    """CREATE TABLE IF NOT EXISTS vocabulary (
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id INT NOT NULL,
        word VARCHAR(190) NOT NULL,
        meaning TEXT NOT NULL,
        category VARCHAR(30) NOT NULL DEFAULT 'Other',
        synonyms TEXT,
        antonyms TEXT,
        example TEXT,
        status VARCHAR(20) NOT NULL DEFAULT 'Learning',
        learned_on VARCHAR(10) NOT NULL,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE KEY uq_user_word (user_id, word),
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
    )""",
    """CREATE TABLE IF NOT EXISTS passages (
        id INT AUTO_INCREMENT PRIMARY KEY,
        title VARCHAR(255) NOT NULL,
        body TEXT NOT NULL,
        level VARCHAR(20) NOT NULL,
        minutes INT NOT NULL DEFAULT 5
    )""",
    """CREATE TABLE IF NOT EXISTS questions (
        id INT AUTO_INCREMENT PRIMARY KEY,
        passage_id INT NOT NULL,
        question TEXT NOT NULL,
        option_a TEXT NOT NULL,
        option_b TEXT NOT NULL,
        option_c TEXT NOT NULL,
        option_d TEXT NOT NULL,
        correct CHAR(1) NOT NULL,
        explanation TEXT NOT NULL,
        FOREIGN KEY (passage_id) REFERENCES passages(id) ON DELETE CASCADE
    )""",
    """CREATE TABLE IF NOT EXISTS attempts (
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id INT NOT NULL,
        passage_id INT NOT NULL,
        score INT NOT NULL,
        total INT NOT NULL,
        completed_at VARCHAR(25) NOT NULL,
        UNIQUE KEY uq_user_passage (user_id, passage_id),
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (passage_id) REFERENCES passages(id) ON DELETE CASCADE
    )""",
    """CREATE TABLE IF NOT EXISTS essays (
        id INT AUTO_INCREMENT PRIMARY KEY,
        title VARCHAR(255) NOT NULL,
        category VARCHAR(100) NOT NULL,
        level VARCHAR(20) NOT NULL,
        length VARCHAR(20) NOT NULL,
        minutes INT NOT NULL,
        body TEXT NOT NULL,
        vocab_word VARCHAR(100) NOT NULL DEFAULT '',
        vocab_meaning VARCHAR(500) NOT NULL DEFAULT ''
    )""",
    """CREATE TABLE IF NOT EXISTS essay_reads (
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id INT NOT NULL,
        essay_id INT NOT NULL,
        completed_at VARCHAR(25) NOT NULL,
        UNIQUE KEY uq_user_essay (user_id, essay_id),
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (essay_id) REFERENCES essays(id) ON DELETE CASCADE
    )""",
    """CREATE TABLE IF NOT EXISTS favourites (
        user_id INT NOT NULL,
        essay_id INT NOT NULL,
        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, essay_id),
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (essay_id) REFERENCES essays(id) ON DELETE CASCADE
    )""",
    """CREATE TABLE IF NOT EXISTS activity (
        id INT AUTO_INCREMENT PRIMARY KEY,
        user_id INT NOT NULL,
        activity_date VARCHAR(10) NOT NULL,
        vocabulary_count INT NOT NULL DEFAULT 0,
        comprehension_count INT NOT NULL DEFAULT 0,
        essay_count INT NOT NULL DEFAULT 0,
        UNIQUE KEY uq_user_date (user_id, activity_date),
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
    )""",
]


def init_db():
    # Create the database itself if it does not exist yet.
    server = connect_db(with_database=False)
    server.execute(f"CREATE DATABASE IF NOT EXISTS `{MYSQL_DATABASE}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
    server.commit()
    server.close()

    db = connect_db()
    for statement in SCHEMA:
        db.execute(statement)
    db.commit()
    db.close()
    seed_content()


def seed_content():
    db = connect_db()
    if db.execute("SELECT COUNT(*) FROM passages").fetchone()[0] == 0:
        passages = [
            ("The Value of Small Habits", "A meaningful change rarely happens in a single day. It often begins with a small action repeated consistently. Reading two pages, learning one new word, or planning tomorrow's tasks may appear ordinary. Over time, these actions become habits. Habits reduce the effort needed to make good choices because a familiar routine is easier to follow than a decision made from the beginning each day. Progress is not always dramatic. Some days feel productive, while others seem slow. The important idea is to continue, review what is working, and adjust when necessary. Small habits can create a strong foundation for learning and personal growth.", "Beginner", 4),
            ("Cities and Green Spaces", "Urban areas provide education, employment, transport and cultural opportunities. Yet as cities expand, natural spaces can become limited. Parks, gardens and tree-lined streets are more than decoration: they offer places to rest, support urban wildlife and help manage rainwater. Trees provide shade and can reduce the heat felt on busy streets. Community gardens also bring neighbours together and give residents a chance to understand where food comes from. Creating greener cities requires thoughtful planning, public participation and long-term care. Even a small green space can improve the character of a neighbourhood when people feel responsible for protecting it.", "Intermediate", 5),
            ("Curiosity as a Learning Skill", "Curiosity is the willingness to notice gaps in one's understanding and investigate them. It changes learning from the passive collection of facts into an active process of questioning. A curious reader pauses over an unfamiliar idea, compares it with existing knowledge and looks for evidence. This approach is useful beyond classrooms. In workplaces, curiosity can reveal why a process is inefficient; in communities, it can encourage people to listen to perspectives different from their own. Curiosity does not mean accepting every claim. Rather, it involves asking careful questions, checking sources and remaining open to revising an opinion when stronger evidence appears.", "Advanced", 6),
        ]
        for title, body, level, mins in passages:
            cur = db.execute("INSERT INTO passages(title,body,level,minutes) VALUES(?,?,?,?)", (title, body, level, mins))
            pid = cur.lastrowid
            qs = [
                ("What is the main idea of the passage?", "A minor detail is always unimportant", "Consistent actions or thoughtful ideas support growth", "Learning should happen only in schools", "Change must be immediate", "B", "The passage develops the value of the central theme through examples."),
                ("Which approach best reflects the passage?", "Avoid reviewing progress", "Accept every statement", "Take thoughtful, consistent action", "Ignore unfamiliar ideas", "C", "The passage encourages deliberate action and reflection."),
                ("What does the word 'foundation' most nearly mean here?", "A basic supporting structure", "A final reward", "A temporary distraction", "A difficult examination", "A", "A foundation is a base on which further progress can be built."),
            ]
            for q in qs:
                db.execute("""INSERT INTO questions(passage_id,question,option_a,option_b,option_c,option_d,correct,explanation)
                              VALUES(?,?,?,?,?,?,?,?)""", (pid, *q))
    if db.execute("SELECT COUNT(*) FROM essays").fetchone()[0] == 0:
        topics = [
            ("Education", "The Importance of Lifelong Learning", "Learning should not end when a person leaves a classroom. New tools, ideas and responsibilities appear throughout life. Lifelong learning helps people adapt, make informed decisions and discover interests they may not have explored earlier. It can happen through books, conversations, practical projects, courses and reflection. The most useful approach is to remain curious and set realistic goals. A person does not need to master everything at once; steady effort can gradually build confidence and understanding."),
            ("Environment", "Everyday Choices and the Environment", "Environmental protection is often discussed through large policies, but daily choices also matter. Saving electricity, avoiding unnecessary waste, reusing useful items and choosing public transport when practical can reduce pressure on resources. Individual action alone cannot solve every environmental challenge, so communities, businesses and governments must also cooperate. Awareness is a starting point: people are more likely to support lasting solutions when they understand how natural systems connect with health, livelihoods and future generations."),
            ("Technology", "Technology and Responsible Communication", "Digital tools make it easier to share ideas, learn skills and stay connected across distance. However, speed does not always lead to understanding. A message can be misunderstood when context is missing, and inaccurate information can spread quickly. Responsible communication means checking facts, respecting privacy and thinking before sharing. Technology is most useful when people combine its convenience with judgement, empathy and a willingness to listen."),
            ("Science", "Why Scientific Thinking Matters", "Scientific thinking begins with questions and develops through observation, evidence and testing. It encourages people to distinguish between a claim and the information that supports it. Scientific knowledge changes when new evidence provides a better explanation. This is not a weakness; it is a strength of a method that allows correction. In everyday life, scientific thinking can help people evaluate headlines, compare choices and understand uncertainty."),
            ("Society", "The Strength of Community", "A community becomes stronger when people recognise that their wellbeing is connected. Neighbours can share knowledge, support local initiatives and create welcoming public spaces. Cooperation does not require everyone to agree on every issue. It requires respectful discussion, fairness and a willingness to contribute. Small acts of participation can build trust, especially when people make decisions transparently and include voices that are often overlooked."),
            ("Current Affairs", "Understanding News with Care", "News helps people understand events beyond their immediate surroundings. Yet a headline rarely contains the full story. Readers benefit from checking publication dates, comparing reliable reports and separating verified information from opinion. It is also useful to notice what a report does not explain. Careful reading does not mean becoming suspicious of everything; it means giving important claims the attention they deserve before forming a view."),
            ("Health and Lifestyle", "Building a Balanced Daily Routine", "A balanced routine creates space for study, rest, movement and relationships. It does not need to be perfect or identical every day. A realistic plan considers a person's responsibilities and energy, then makes room for small improvements. Regular sleep, nourishing meals, enjoyable activity and breaks can support concentration. When a routine becomes difficult to maintain, reviewing it calmly is more helpful than abandoning it entirely."),
            ("Leadership", "Leadership Through Listening", "Leadership is not limited to giving instructions. Good leaders listen carefully, explain decisions and make it easier for others to contribute. They accept responsibility when plans need to change and share credit when a team succeeds. Listening can reveal problems early and help people feel respected. Leadership therefore combines direction with humility: it involves helping a group move towards a shared goal while learning from its members."),
            ("Communication Skills", "The Art of Clear Communication", "Clear communication begins with understanding the audience and purpose. A useful message uses familiar language, an organised structure and examples when needed. Listening is equally important because communication is an exchange, not simply a performance. Asking a thoughtful question can prevent confusion. With practice, people can express complex ideas more clearly while remaining respectful of different viewpoints."),
            ("Personal Development", "Confidence Through Preparation", "Confidence is often strengthened by preparation rather than by waiting to feel completely ready. Breaking a large task into smaller steps makes it easier to begin. Practice reveals what needs improvement, while feedback offers another perspective. Mistakes can provide useful information when they are examined without harsh judgement. Over time, preparation helps people approach unfamiliar situations with greater calm and flexibility."),
            ("History and Culture", "Why Cultural Heritage Matters", "Cultural heritage connects communities with stories, skills, art and traditions passed between generations. It can be found in architecture, language, music, food and everyday customs. Preserving heritage does not mean refusing change. Communities can protect meaningful traditions while allowing them to develop in new circumstances. Learning about different cultures also encourages respect and helps people recognise both shared experiences and distinct histories."),
            ("Social Issues", "The Importance of Equal Opportunity", "Equal opportunity means that a person's background should not unfairly prevent them from learning, working or participating in society. Removing barriers may require accessible spaces, fair policies, good information and support for people facing different challenges. Equality is not achieved by treating every situation as identical; it often requires understanding what support makes participation genuinely possible. Progress depends on listening to affected communities and evaluating whether solutions work."),
        ]
        sizes = [("Short", 3), ("Medium", 5), ("Long", 7)]
        for cat, base_title, body in topics:
            for i, (length, mins) in enumerate(sizes):
                title = base_title if i == 0 else f"{base_title}: Part {i + 1}"
                extended = body if i == 0 else body + " " + body + (" A thoughtful approach combines awareness with practical action. People can begin by identifying one manageable step, learning from the result and sharing useful ideas with others. Consistency and cooperation make improvement more sustainable." if i == 1 else " " + body)
                level = ["Beginner", "Intermediate", "Advanced"][i]
                db.execute("INSERT INTO essays(title,category,level,length,minutes,body) VALUES(?,?,?,?,?,?)",
                           (title, cat, level, length, mins, extended))
        # 12 categories x 3 essays = 36 carefully curated original entries; add 64 topic-specific variations for 100 total.
        extra_topics = [
            ("Education", "Learning with a Growth Mindset"), ("Environment", "Protecting Local Biodiversity"),
            ("Technology", "Digital Literacy for Everyone"), ("Science", "Science in Everyday Decisions"),
            ("Society", "Respecting Different Perspectives"), ("Current Affairs", "Media Literacy in a Changing World"),
            ("Health and Lifestyle", "The Role of Rest in Learning"), ("Leadership", "Teamwork and Shared Responsibility"),
            ("Communication Skills", "Listening as a Communication Skill"), ("Personal Development", "Setting Realistic Goals"),
            ("History and Culture", "Museums as Places of Discovery"), ("Social Issues", "Making Public Spaces Accessible"),
        ]
        for n in range(64):
            cat, title = extra_topics[n % len(extra_topics)]
            seed_body = topics[n % len(topics)][2]
            suffix = [
                "A practical way to explore this subject is to notice how it appears in everyday life. Discussing examples with others can reveal details that one person might miss.",
                "Long-term progress depends on informed choices, shared responsibility and the willingness to learn from results. Small steps become more meaningful when they are connected to a clear purpose."
            ][(n // len(extra_topics)) % 2]
            db.execute("INSERT INTO essays(title,category,level,length,minutes,body) VALUES(?,?,?,?,?,?)",
                       (f"{title} – Perspective {n + 1}", cat, ["Beginner", "Intermediate", "Advanced"][n % 3],
                        ["Short", "Medium", "Long"][n % 3], 3 + n % 6, seed_body + " " + suffix))
    expand_learning_library(db)
    db.commit()
    db.close()


def expand_learning_library(db):
    """Top up WORDLY to exactly 730 passages and 1,000 essays, without duplicating on restart."""
    import re

    categories = [
        ("Education", "learning strategies"), ("Environment", "local ecosystems"),
        ("Technology", "digital responsibility"), ("Science", "scientific discovery"),
        ("Society", "community cooperation"), ("Current Affairs", "understanding the news"),
        ("Health and Lifestyle", "balanced daily routines"), ("Leadership", "thoughtful leadership"),
        ("Communication Skills", "clear communication"), ("Personal Development", "personal growth"),
        ("History and Culture", "cultural heritage"), ("Social Issues", "equal opportunity"),
        ("Arts and Literature", "creative expression"), ("Civic Awareness", "active citizenship"),
        ("Economics", "everyday economic choices"), ("Travel and Geography", "places and people"),
        ("Innovation", "practical problem solving"), ("Teamwork", "shared responsibility"),
        ("Media Literacy", "careful interpretation of information"), ("Nature", "the natural world"),
    ]
    vocabulary = [
        ("resilient", "able to recover and continue after difficulty"),
        ("meticulous", "showing great care and attention to detail"),
        ("eloquent", "fluent, persuasive and expressive in speaking or writing"),
        ("pragmatic", "focused on practical results and sensible solutions"),
        ("benevolent", "kind, generous and willing to do good"),
        ("ambiguous", "having more than one possible meaning"),
        ("innovative", "introducing a fresh idea or method"),
        ("diligent", "careful and persistent in completing work"),
        ("empathetic", "able to understand another person's feelings"),
        ("sustainable", "able to continue without exhausting resources"),
        ("concise", "brief but clear and complete"),
        ("impartial", "fair and not favouring one side"),
        ("plausible", "seeming reasonable or likely to be true"),
        ("adaptable", "able to adjust to new conditions"),
        ("coherent", "logical, clear and well organised"),
        ("profound", "very deep or having great importance"),
        ("versatile", "able to be used in many different ways"),
        ("candid", "honest and direct"),
        ("deteriorate", "to become worse in quality or condition"),
        ("alleviate", "to make a problem or difficulty less severe"),
    ]

    def make_reading(topic, category, index, kind):
        # Seven original, topic-focused sentences create a substantial 155–185 word reading.
        variants = [
            f"The subject of {topic} becomes easier to understand when it is connected with situations people encounter in ordinary life.",
            f"A useful starting point is to observe the choices, habits and shared conditions that influence {topic} in different communities.",
            f"Reliable understanding grows when readers compare examples, ask precise questions and distinguish evidence from assumptions or personal impressions.",
            f"People may approach the same challenge in different ways because their experiences, resources and responsibilities are not always identical.",
            f"Listening to several perspectives can reveal details that a quick judgement might overlook and can make a discussion more balanced.",
            f"Small improvements are often more practical when they are planned carefully, reviewed regularly and adjusted after people notice what works.",
            f"Schools, families, organisations and local groups can all contribute by sharing knowledge and making useful information easier to access.",
            f"Progress should be considered over time rather than measured through one event, because meaningful change often develops gradually.",
            f"It is also important to recognise limitations, check the quality of information and remain willing to revise an opinion when facts change.",
            f"When individuals act thoughtfully and cooperate with others, the ideas surrounding {topic} can become more relevant to everyday decisions.",
            f"This approach encourages curiosity instead of hurried conclusions and helps people explain not only what they think, but why they think it.",
            f"A thoughtful reader can apply these lessons by noticing one example, considering its wider effects and discussing possible improvements respectfully.",
        ]
        # Rotate sentence order and add a distinct closing reflection for each item.
        shift = index % len(variants)
        sentences = variants[shift:] + variants[:shift]
        closing = [
            "The central lesson is to stay observant, be fair to different experiences and turn useful knowledge into responsible action.",
            "In this way, careful attention can transform a broad subject into a set of clear ideas that people can use.",
            "The strongest results usually come from patience, informed choices and a willingness to learn from both success and difficulty.",
        ][index % 3]
        text = " ".join(sentences[:7] + [closing])
        words = re.findall(r"\b[\w’'-]+\b", text)
        if len(words) < 150:
            text += " " + "People can begin with one manageable step, review its outcome and share what they learn so that others may benefit too."
            words = re.findall(r"\b[\w’'-]+\b", text)
        if len(words) > 195:
            text = " ".join(words[:190]) + "."
        return text

    # Ensure every pre-existing reading also meets the requested length.
    for row in db.execute("SELECT id,title,body FROM passages").fetchall():
        count = len(re.findall(r"\b[\w’'-]+\b", row["body"]))
        if count < 150:
            body = make_reading(row["title"], "Reading", row["id"], "passage")
        elif count > 200:
            body = " ".join(re.findall(r"\b[\w’'-]+\b", row["body"])[:190]) + "."
        else:
            body = row["body"]
        if body != row["body"]:
            db.execute("UPDATE passages SET body=? WHERE id=?", (body, row["id"]))
    for row in db.execute("SELECT id,title,body,vocab_word,vocab_meaning FROM essays").fetchall():
        body = row["body"]
        count = len(re.findall(r"\b[\w’'-]+\b", body))
        if count < 150:
            body = make_reading(row["title"], "Essay", row["id"], "essay")
        elif count > 200:
            body = " ".join(re.findall(r"\b[\w’'-]+\b", body)[:190]) + "."
        word, meaning = row["vocab_word"], row["vocab_meaning"]
        if not word:
            word, meaning = vocabulary[(row["id"] - 1) % len(vocabulary)]
        db.execute("UPDATE essays SET body=?,vocab_word=?,vocab_meaning=? WHERE id=?", (body, word, meaning, row["id"]))

    passage_count = db.execute("SELECT COUNT(*) FROM passages").fetchone()[0]
    while passage_count < 730:
        idx = passage_count + 1
        category, topic = categories[(idx - 1) % len(categories)]
        level = ("Beginner", "Intermediate", "Advanced")[(idx - 1) % 3]
        title = f"{category}: Reading Practice {idx:03d}"
        body = make_reading(topic, category, idx, "passage")
        cur = db.execute("INSERT INTO passages(title,body,level,minutes) VALUES(?,?,?,?)", (title, body, level, 5 + idx % 4))
        pid = cur.lastrowid
        questions = [
            ("What is the main idea of this passage?", "To encourage careful understanding and practical action", "To suggest that every problem has one instant answer", "To discourage discussion", "To focus on memorising unrelated facts", "A", "The passage highlights observation, evidence, cooperation and thoughtful action."),
            ("Which habit does the passage recommend?", "Making assumptions quickly", "Ignoring other perspectives", "Checking information and considering different views", "Avoiding reflection", "C", "Careful reading includes checking evidence and listening to different perspectives."),
            ("What can help meaningful progress develop?", "One dramatic event only", "Patience, review and cooperation", "Avoiding feedback", "Keeping information to oneself", "B", "The passage explains that progress develops through steady and informed effort."),
        ]
        for question in questions:
            db.execute("INSERT INTO questions(passage_id,question,option_a,option_b,option_c,option_d,correct,explanation) VALUES(?,?,?,?,?,?,?,?)", (pid, *question))
        passage_count += 1

    essay_count = db.execute("SELECT COUNT(*) FROM essays").fetchone()[0]
    while essay_count < 1000:
        idx = essay_count + 1
        category, topic = categories[(idx - 1) % len(categories)]
        level = ("Beginner", "Intermediate", "Advanced")[(idx - 1) % 3]
        length = ("Short", "Medium", "Long")[(idx - 1) % 3]
        word, meaning = vocabulary[(idx - 1) % len(vocabulary)]
        title = f"{category}: Essay Collection {idx:04d}"
        body = make_reading(topic, category, idx + 17, "essay")
        db.execute("INSERT INTO essays(title,category,level,length,minutes,body,vocab_word,vocab_meaning) VALUES(?,?,?,?,?,?,?,?)",
                   (title, category, level, length, 5 + idx % 5, body, word, meaning))
        essay_count += 1


EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._%+-]{0,62}[A-Za-z0-9])?@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,}$")


def is_valid_email(email):
    """Requires a proper address such as name@gmail.com (local part, @, domain, dot, extension)."""
    return bool(email) and len(email) <= 254 and ".." not in email and EMAIL_PATTERN.match(email) is not None


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "info")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper


@app.before_request
def csrf_setup():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(16)


@app.context_processor
def inject_globals():
    return {"csrf_token": session.get("csrf_token", "")}


def validate_csrf():
    token = request.form.get("csrf_token", "")
    if not token or token != session.get("csrf_token"):
        abort(400, description="Your form session expired. Please go back and try again.")


def current_user():
    if "user_id" not in session:
        return None
    return get_db().execute("SELECT id,full_name,email,bio,profile_image,created_at FROM users WHERE id=?", (session["user_id"],)).fetchone()


def log_activity(user_id, field):
    today = date.today().isoformat()
    db = get_db()
    db.execute("INSERT IGNORE INTO activity(user_id,activity_date) VALUES(?,?)", (user_id, today))
    db.execute(f"UPDATE activity SET {field}={field}+1 WHERE user_id=? AND activity_date=?", (user_id, today))


def date_window(period):
    today = date.today()
    if period == "month":
        start = today.replace(day=1)
        end = today
    elif period == "year":
        start = today.replace(month=1, day=1)
        end = today
    else:
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=6)
    return start, end


def dashboard_data(user_id, period="week"):
    db = get_db()
    start, end = date_window(period)
    start_s, end_s = start.isoformat(), end.isoformat()
    words = db.execute("SELECT COUNT(*) FROM vocabulary WHERE user_id=?", (user_id,)).fetchone()[0]
    comps = db.execute("SELECT COUNT(*) FROM attempts WHERE user_id=?", (user_id,)).fetchone()[0]
    essays = db.execute("SELECT COUNT(*) FROM essay_reads WHERE user_id=?", (user_id,)).fetchone()[0]
    mastered = db.execute("SELECT COUNT(*) FROM vocabulary WHERE user_id=? AND status='Mastered'", (user_id,)).fetchone()[0]
    category_rows = db.execute("SELECT category,COUNT(*) n FROM vocabulary WHERE user_id=? GROUP BY category", (user_id,)).fetchall()
    labels, word_counts, comp_counts, essay_counts = [], [], [], []
    days = (end - start).days + 1
    for i in range(days):
        d = start + timedelta(days=i)
        labels.append(d.strftime("%a %d") if period != "week" else d.strftime("%A"))
        row = db.execute("SELECT COUNT(*) FROM vocabulary WHERE user_id=? AND learned_on=?", (user_id, d.isoformat())).fetchone()[0]
        comp = db.execute("SELECT COUNT(*) FROM attempts WHERE user_id=? AND substr(completed_at,1,10)=?", (user_id, d.isoformat())).fetchone()[0]
        essay = db.execute("SELECT COUNT(*) FROM essay_reads WHERE user_id=? AND substr(completed_at,1,10)=?", (user_id, d.isoformat())).fetchone()[0]
        word_counts.append(row); comp_counts.append(comp); essay_counts.append(essay)
    growth_rows = db.execute("""SELECT learned_on,COUNT(*) n FROM vocabulary
        WHERE user_id=? AND learned_on>=? AND learned_on<=? GROUP BY learned_on ORDER BY learned_on""",
        (user_id, start_s, end_s)).fetchall()
    growth_map = {r["learned_on"]: r["n"] for r in growth_rows}
    running, growth = 0, []
    for i in range(days):
        d = start + timedelta(days=i)
        running += growth_map.get(d.isoformat(), 0)
        growth.append(running)
    activity_total = sum(word_counts) + sum(comp_counts) + sum(essay_counts)
    # Transparent score: 2 points per word, 10 per quiz, and 5 per essay.
    week_start = date.today() - timedelta(days=date.today().weekday())
    week_end = week_start + timedelta(days=6)
    weekly_words = db.execute("SELECT COUNT(*) FROM vocabulary WHERE user_id=? AND learned_on BETWEEN ? AND ?", (user_id, week_start.isoformat(), week_end.isoformat())).fetchone()[0]
    weekly_comps = db.execute("SELECT COUNT(*) FROM attempts WHERE user_id=? AND substr(completed_at,1,10) BETWEEN ? AND ?", (user_id, week_start.isoformat(), week_end.isoformat())).fetchone()[0]
    weekly_essays = db.execute("SELECT COUNT(*) FROM essay_reads WHERE user_id=? AND substr(completed_at,1,10) BETWEEN ? AND ?", (user_id, week_start.isoformat(), week_end.isoformat())).fetchone()[0]
    weekly_score = weekly_words * 2 + weekly_comps * 10 + weekly_essays * 5
    active_days = 0
    for i in range(7):
        d = week_start + timedelta(days=i)
        has_activity = db.execute("SELECT (SELECT COUNT(*) FROM vocabulary WHERE user_id=? AND learned_on=?) + (SELECT COUNT(*) FROM attempts WHERE user_id=? AND substr(completed_at,1,10)=?) + (SELECT COUNT(*) FROM essay_reads WHERE user_id=? AND substr(completed_at,1,10)=?)", (user_id,d.isoformat(),user_id,d.isoformat(),user_id,d.isoformat())).fetchone()[0]
        active_days += 1 if has_activity else 0
    weekly_progress = min(100, round(active_days / 5 * 100))
    streak = 0
    check_day = date.today()
    for offset in range(365):
        ds = (check_day - timedelta(days=offset)).isoformat()
        has = db.execute("""SELECT 1 FROM DUAL WHERE
          EXISTS(SELECT 1 FROM vocabulary WHERE user_id=? AND learned_on=?) OR
          EXISTS(SELECT 1 FROM attempts WHERE user_id=? AND substr(completed_at,1,10)=?) OR
          EXISTS(SELECT 1 FROM essay_reads WHERE user_id=? AND substr(completed_at,1,10)=?)""",
          (user_id, ds, user_id, ds, user_id, ds)).fetchone()
        if has: streak += 1
        elif offset == 0: continue
        else: break
    return {
        "words": words, "comps": comps, "essays": essays, "mastered": mastered,
        "mastery": round((mastered / words) * 100) if words else 0,
        "categories": [{"label": r["category"], "count": r["n"]} for r in category_rows],
        "labels": labels, "word_counts": word_counts, "comp_counts": comp_counts,
        "essay_counts": essay_counts, "growth": growth, "activity_total": activity_total,
        "streak": streak, "period": period, "start": start_s, "end": end_s,
        "weekly_score": weekly_score, "weekly_progress": weekly_progress
    }


@app.route("/")
def home():
    return render_template("home.html", user=current_user())


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        validate_csrf()
        name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        if not name or len(name) > 80:
            flash("Please enter your name (maximum 80 characters).", "error")
        elif not is_valid_email(email):
            flash("Please enter a valid email address, for example name@gmail.com.", "error")
        elif len(password) < 8:
            flash("Password must contain at least 8 characters.", "error")
        elif password != confirm:
            flash("Passwords do not match.", "error")
        else:
            try:
                cur = get_db().execute("INSERT INTO users(full_name,email,password_hash) VALUES(?,?,?)",
                    (name, email, generate_password_hash(password)))
                get_db().commit()
                session.clear()
                session["user_id"] = cur.lastrowid
                session["csrf_token"] = secrets.token_hex(16)
                flash("Welcome to WORDLY! Your learning journey starts here.", "success")
                return redirect(url_for("dashboard"))
            except IntegrityError:
                flash("An account with that email already exists.", "error")
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        validate_csrf()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = get_db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone() if is_valid_email(email) else None
        if not is_valid_email(email):
            flash("Please enter a valid email address, for example name@gmail.com.", "error")
            return render_template("login.html")
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["csrf_token"] = secrets.token_hex(16)
            flash("You're logged in. Welcome back!", "success")
            return redirect(url_for("dashboard"))
        flash("Incorrect email or password.", "error")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    validate_csrf()
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("home"))


@app.route("/dashboard")
@login_required
def dashboard():
    period = request.args.get("period", "week")
    if period not in ("week", "month", "year"): period = "week"
    data = dashboard_data(session["user_id"], period)
    return render_template("dashboard.html", user=current_user(), data=data)


@app.route("/comprehensions")
@login_required
def comprehensions():
    q = request.args.get("q", "").strip()
    level = request.args.get("level", "All")
    sql = "SELECT p.*, (SELECT score FROM attempts a WHERE a.passage_id=p.id AND a.user_id=?) AS score FROM passages p WHERE 1=1"
    params = [session["user_id"]]
    if q:
        sql += " AND (p.title LIKE ? OR p.body LIKE ?)"; params.extend([f"%{q}%", f"%{q}%"])
    if level in ("Beginner", "Intermediate", "Advanced"):
        sql += " AND p.level=?"; params.append(level)
    sql += " ORDER BY p.id"
    passages = get_db().execute(sql, params).fetchall()
    return render_template("comprehensions.html", user=current_user(), passages=passages, q=q, level=level)


@app.route("/comprehension/<int:passage_id>", methods=["GET", "POST"])
@login_required
def comprehension_detail(passage_id):
    db = get_db()
    passage = db.execute("SELECT * FROM passages WHERE id=?", (passage_id,)).fetchone()
    if not passage: abort(404)
    questions = db.execute("SELECT * FROM questions WHERE passage_id=?", (passage_id,)).fetchall()
    previous = db.execute("SELECT * FROM attempts WHERE user_id=? AND passage_id=?", (session["user_id"], passage_id)).fetchone()
    if request.method == "POST":
        validate_csrf()
        score = 0
        for question in questions:
            if request.form.get(f"q{question['id']}") == question["correct"]:
                score += 1
        completed = datetime.now().isoformat(timespec="seconds")
        db.execute("""INSERT INTO attempts(user_id,passage_id,score,total,completed_at) VALUES(?,?,?,?,?)
            ON DUPLICATE KEY UPDATE score=VALUES(score),total=VALUES(total),completed_at=VALUES(completed_at)""",
            (session["user_id"], passage_id, score, len(questions), completed))
        db.commit()
        return render_template("comprehension_result.html", user=current_user(), passage=passage,
                               questions=questions, score=score, total=len(questions))
    return render_template("comprehension_detail.html", user=current_user(), passage=passage,
                           questions=questions, previous=previous)


@app.route("/vocabulary", methods=["GET", "POST"])
@login_required
def vocabulary():
    db = get_db()
    if request.method == "POST":
        validate_csrf()
        word = request.form.get("word", "").strip()
        meaning = request.form.get("meaning", "").strip()
        category = request.form.get("category", "Other")
        status = request.form.get("status", "Learning")
        if not word or not meaning:
            flash("Word and meaning are required.", "error")
        elif category not in ("Noun", "Verb", "Adjective", "Adverb", "Other") or status not in ("Learning", "Revised", "Mastered"):
            flash("Please choose valid word options.", "error")
        else:
            try:
                db.execute("""INSERT INTO vocabulary(user_id,word,meaning,category,synonyms,antonyms,example,status,learned_on)
                    VALUES(?,?,?,?,?,?,?,?,?)""", (session["user_id"], word, meaning, category,
                    request.form.get("synonyms","").strip(), request.form.get("antonyms","").strip(),
                    request.form.get("example","").strip(), status, request.form.get("learned_on") or date.today().isoformat()))
                log_activity(session["user_id"], "vocabulary_count")
                db.commit()
                flash(f'"{word}" was added to your journal.', "bear_success")
                return redirect(url_for("vocabulary"))
            except IntegrityError:
                flash("You have already saved that word.", "error")
    q = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "All")
    sql = "SELECT * FROM vocabulary WHERE user_id=?"; params = [session["user_id"]]
    if q:
        sql += " AND (word LIKE ? OR meaning LIKE ?)"; params.extend([f"%{q}%", f"%{q}%"])
    if status_filter in ("Learning", "Revised", "Mastered"):
        sql += " AND status=?"; params.append(status_filter)
    sql += " ORDER BY learned_on DESC, id DESC"
    words = db.execute(sql, params).fetchall()
    return render_template("vocabulary.html", user=current_user(), words=words, q=q, status_filter=status_filter)


@app.route("/vocabulary/<int:word_id>/edit", methods=["POST"])
@login_required
def edit_word(word_id):
    validate_csrf()
    status = request.form.get("status", "Learning")
    if status not in ("Learning", "Revised", "Mastered"): abort(400)
    db = get_db()
    db.execute("UPDATE vocabulary SET status=? WHERE id=? AND user_id=?", (status, word_id, session["user_id"]))
    db.commit()
    flash("Vocabulary status updated.", "success")
    return redirect(url_for("vocabulary"))


@app.route("/vocabulary/<int:word_id>/delete", methods=["POST"])
@login_required
def delete_word(word_id):
    validate_csrf()
    db = get_db()
    db.execute("DELETE FROM vocabulary WHERE id=? AND user_id=?", (word_id, session["user_id"]))
    db.commit()
    flash("Word deleted from your journal.", "info")
    return redirect(url_for("vocabulary"))


@app.route("/essays")
@login_required
def essays():
    db = get_db()
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "All")
    length = request.args.get("length", "All")
    sql = """SELECT e.*, EXISTS(SELECT 1 FROM favourites f WHERE f.essay_id=e.id AND f.user_id=?) favourite,
        EXISTS(SELECT 1 FROM essay_reads r WHERE r.essay_id=e.id AND r.user_id=?) completed
        FROM essays e WHERE 1=1"""
    params = [session["user_id"], session["user_id"]]
    if q:
        sql += " AND (e.title LIKE ? OR e.body LIKE ?)"; params.extend([f"%{q}%", f"%{q}%"])
    if category != "All":
        sql += " AND e.category=?"; params.append(category)
    if length in ("Short", "Medium", "Long"):
        sql += " AND e.length=?"; params.append(length)
    sql += " ORDER BY e.category,e.id"
    rows = db.execute(sql, params).fetchall()
    categories = [r["category"] for r in db.execute("SELECT DISTINCT category FROM essays ORDER BY category")]
    return render_template("essays.html", user=current_user(), essays=rows, categories=categories,
                           q=q, category=category, length=length)


@app.route("/essay/<int:essay_id>")
@login_required
def essay_detail(essay_id):
    db = get_db()
    essay = db.execute("SELECT * FROM essays WHERE id=?", (essay_id,)).fetchone()
    if not essay: abort(404)
    favourite = db.execute("SELECT 1 FROM favourites WHERE user_id=? AND essay_id=?", (session["user_id"], essay_id)).fetchone()
    completed = db.execute("SELECT 1 FROM essay_reads WHERE user_id=? AND essay_id=?", (session["user_id"], essay_id)).fetchone()
    return render_template("essay_detail.html", user=current_user(), essay=essay, favourite=bool(favourite), completed=bool(completed))


@app.route("/essay/<int:essay_id>/favourite", methods=["POST"])
@login_required
def toggle_favourite(essay_id):
    validate_csrf()
    db = get_db()
    exists = db.execute("SELECT 1 FROM favourites WHERE user_id=? AND essay_id=?", (session["user_id"], essay_id)).fetchone()
    if exists:
        db.execute("DELETE FROM favourites WHERE user_id=? AND essay_id=?", (session["user_id"], essay_id))
    else:
        db.execute("INSERT IGNORE INTO favourites(user_id,essay_id) VALUES(?,?)", (session["user_id"], essay_id))
    db.commit()
    return redirect(url_for("essay_detail", essay_id=essay_id))


@app.route("/essay/<int:essay_id>/complete", methods=["POST"])
@login_required
def complete_essay(essay_id):
    validate_csrf()
    db = get_db()
    exists = db.execute("SELECT id FROM essays WHERE id=?", (essay_id,)).fetchone()
    if not exists: abort(404)
    db.execute("INSERT IGNORE INTO essay_reads(user_id,essay_id,completed_at) VALUES(?,?,?)",
               (session["user_id"], essay_id, datetime.now().isoformat(timespec="seconds")))
    db.commit()
    flash("Essay added to your completed reading history.", "success")
    return redirect(url_for("essay_detail", essay_id=essay_id))


@app.route("/reports")
@login_required
def reports():
    data = dashboard_data(session["user_id"], "week")
    db = get_db()
    previous_start = (date.today() - timedelta(days=date.today().weekday() + 7)).isoformat()
    previous_end = (date.today() - timedelta(days=date.today().weekday() + 1)).isoformat()
    prev_words = db.execute("SELECT COUNT(*) FROM vocabulary WHERE user_id=? AND learned_on BETWEEN ? AND ?",
                            (session["user_id"], previous_start, previous_end)).fetchone()[0]
    prev_comps = db.execute("SELECT COUNT(*) FROM attempts WHERE user_id=? AND substr(completed_at,1,10) BETWEEN ? AND ?",
                            (session["user_id"], previous_start, previous_end)).fetchone()[0]
    prev_essays = db.execute("SELECT COUNT(*) FROM essay_reads WHERE user_id=? AND substr(completed_at,1,10) BETWEEN ? AND ?",
                            (session["user_id"], previous_start, previous_end)).fetchone()[0]
    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    active = []
    for i in range(7):
        d = (week_start + timedelta(days=i)).isoformat()
        count = db.execute("""SELECT
            (SELECT COUNT(*) FROM vocabulary WHERE user_id=? AND learned_on=?) +
            (SELECT COUNT(*) FROM attempts WHERE user_id=? AND substr(completed_at,1,10)=?) +
            (SELECT COUNT(*) FROM essay_reads WHERE user_id=? AND substr(completed_at,1,10)=?)""",
            (session["user_id"],d,session["user_id"],d,session["user_id"],d)).fetchone()[0]
        active.append((count, (week_start + timedelta(days=i)).strftime("%A")))
    active_day = max(active)[1] if max(active)[0] else "Not yet recorded"
    return render_template("reports.html", user=current_user(), data=data, prev_words=prev_words,
                           prev_comps=prev_comps, prev_essays=prev_essays, active_day=active_day)


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    db = get_db()
    if request.method == "POST":
        validate_csrf()
        name = request.form.get("full_name", "").strip()
        bio = request.form.get("bio", "").strip()
        image = request.files.get("profile_image")
        if not name or len(name) > 80:
            flash("Please enter a name up to 80 characters.", "error")
        elif len(bio) > 160:
            flash("Your bio must be 160 characters or fewer.", "error")
        else:
            image_name = None
            if image and image.filename:
                safe_name = secure_filename(image.filename)
                extension = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""
                if extension not in ALLOWED_PROFILE_EXTENSIONS:
                    flash("Please upload a PNG, JPG, JPEG or WEBP profile picture.", "error")
                    return redirect(url_for("profile"))
                image.seek(0, os.SEEK_END)
                image_size = image.tell()
                image.seek(0)
                if image_size > 2 * 1024 * 1024:
                    flash("Profile pictures must be 2 MB or smaller.", "error")
                    return redirect(url_for("profile"))
                header = image.read(12)
                image.seek(0)
                valid_image = ((extension == "png" and header.startswith(b"\x89PNG\r\n\x1a\n")) or
                               (extension in ("jpg", "jpeg") and header.startswith(b"\xff\xd8\xff")) or
                               (extension == "webp" and header[:4] == b"RIFF" and header[8:12] == b"WEBP"))
                if not valid_image:
                    flash("That file does not look like a valid image. Please choose a PNG, JPG or WEBP picture.", "error")
                    return redirect(url_for("profile"))
                image_name = f"user_{session['user_id']}_{secrets.token_hex(8)}.{extension}"
                image.save(os.path.join(PROFILE_UPLOAD_DIR, image_name))
            if image_name:
                db.execute("UPDATE users SET full_name=?,bio=?,profile_image=? WHERE id=?",
                           (name, bio, image_name, session["user_id"]))
            else:
                db.execute("UPDATE users SET full_name=?,bio=? WHERE id=?",
                           (name, bio, session["user_id"]))
            db.commit()
            flash("Your little corner of WORDLY is updated!", "success")
            return redirect(url_for("profile"))
    stats = db.execute("""SELECT
        (SELECT COUNT(*) FROM vocabulary WHERE user_id=?) AS words,
        (SELECT COUNT(*) FROM attempts WHERE user_id=?) AS readings,
        (SELECT COUNT(*) FROM essay_reads WHERE user_id=?) AS essays""",
        (session["user_id"], session["user_id"], session["user_id"])).fetchone()
    recent_words = db.execute("SELECT word,meaning,learned_on,status FROM vocabulary WHERE user_id=? ORDER BY id DESC LIMIT 6",
                              (session["user_id"],)).fetchall()
    return render_template("profile.html", user=current_user(), stats=stats, recent_words=recent_words)


@app.errorhandler(404)
def not_found(_error):
    return render_template("error.html", code=404, message="We couldn't find that page.", user=current_user()), 404


@app.errorhandler(400)
def bad_request(error):
    return render_template("error.html", code=400, message=getattr(error, "description", "That request could not be processed."), user=current_user()), 400


@app.errorhandler(pymysql.err.MySQLError)
def database_error(error):
    # Shows connection/setup problems (wrong password, MySQL not running, ...) instead of a blank 500.
    app.logger.exception("MySQL error")
    return render_template("error.html", code=500,
                           message=f"Database error: {error}. Check your .env settings and that MySQL is running.",
                           user=None), 500


init_db()

if __name__ == "__main__":
    app.run(debug=True)
