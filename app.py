
from urllib.parse import urlparse, unquote
from flask import Flask, render_template, request, redirect, session
import mysql.connector
import os
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "curio-local-key")


# Connect to the Curio database.

# Connect to the Curio database.
def connect_database():
    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise ValueError("DATABASE_URL is not configured")

    parsed_url = urlparse(database_url)

    return mysql.connector.connect(
        host=parsed_url.hostname,
        port=parsed_url.port or 3306,
        user=unquote(parsed_url.username or ""),
        password=unquote(parsed_url.password or ""),
        database=parsed_url.path.lstrip("/")
    )



db = connect_database()
cursor = db.cursor()


# Check the database connection before each request.
@app.before_request
def check_database():
    global db, cursor

    try:
        db.ping(reconnect=True, attempts=3, delay=1)
    except mysql.connector.Error:
        db = connect_database()

    cursor = db.cursor()


# Get a valid learning level.
def get_level():
    level = request.args.get("level", session.get("level", "Beginner"))

    if level not in ["Beginner", "Intermediate", "Advanced"]:
        level = session.get("level", "Beginner")

    return level


# Home page.
@app.route("/")
def home():
    if "user_id" not in session:
        return redirect("/welcome")

    return render_template("index.html")


# Welcome page.
@app.route("/welcome")
def welcome():
    return render_template("welcome.html")


# Save the user's name and learning level.
@app.route("/start", methods=["POST"])
def start():
    name = request.form.get("name", "").strip()
    level = request.form.get("level", "Beginner")

    if not name or level not in ["Beginner", "Intermediate", "Advanced"]:
        return redirect("/welcome")

    cursor.execute(
        "SELECT user_id FROM users WHERE name = %s LIMIT 1",
        (name,)
    )
    user = cursor.fetchone()

    if user:
        user_id = user[0]

        cursor.execute(
            "UPDATE users SET level = %s WHERE user_id = %s",
            (level, user_id)
        )
    else:
        cursor.execute(
            "INSERT INTO users (name, level) VALUES (%s, %s)",
            (name, level)
        )
        user_id = cursor.lastrowid

    db.commit()

    session["user_id"] = user_id
    session["name"] = name
    session["level"] = level

    return redirect("/")


# Display all topics.
@app.route("/topics")
def topics():
    cursor.execute(
        "SELECT topic_id, title, category, description "
        "FROM topics ORDER BY topic_id"
    )
    topic_list = cursor.fetchall()

    return render_template(
        "topics.html",
        topics=topic_list,
        level=get_level()
    )


# Search topic titles.
@app.route("/search")
def search():
    query = request.args.get("q", "").strip()
    user_id = session.get("user_id")

    cursor.execute(
        "SELECT topic_id, title, category, description "
        "FROM topics WHERE title LIKE %s ORDER BY topic_id",
        ("%" + query + "%",)
    )
    results = cursor.fetchall()

    # Record the matching topics for Trending.
    if user_id and query:
        for topic in results:
            cursor.execute(
                "INSERT INTO search_history "
                "(user_id, topic_id, search_date) "
                "VALUES (%s, %s, CURDATE())",
                (user_id, topic[0])
            )

        db.commit()

    return render_template(
        "search.html",
        results=results,
        query=query,
        level=get_level()
    )


# Choose a random topic.
@app.route("/surprise")
def surprise():
    cursor.execute(
        "SELECT topic_id FROM topics ORDER BY RAND() LIMIT 1"
    )
    topic = cursor.fetchone()

    if not topic:
        return redirect("/topics")

    return render_template(
        "surprise.html",
        topic_id=topic[0],
        level=get_level()
    )


# Display a topic at the selected learning level.
@app.route("/topic/<int:topic_id>")
def topic(topic_id):
    level = get_level()

    cursor.execute(
        "SELECT topic_id, title, category, description, fun_fact "
        "FROM topics WHERE topic_id = %s",
        (topic_id,)
    )
    topic_data = cursor.fetchone()

    if not topic_data:
        return redirect("/topics")

    cursor.execute(
        "SELECT explanation FROM topic_content "
        "WHERE topic_id = %s AND level = %s LIMIT 1",
        (topic_id, level)
    )
    explanation = cursor.fetchone()

    # Find related topics.
    cursor.execute(
        "SELECT topics.topic_id, topics.title "
        "FROM rabbit_hole "
        "JOIN topics "
        "ON rabbit_hole.related_topic_id = topics.topic_id "
        "WHERE rabbit_hole.topic_id = %s",
        (topic_id,)
    )
    related_topics = cursor.fetchall()

    return render_template(
        "topic.html",
        topic=topic_data,
        explanation=explanation,
        level=level,
        related_topics=related_topics
    )


# Create a five-question quiz from the topic's category.
@app.route("/quiz/<int:topic_id>")
def quiz(topic_id):
    level = get_level()

    cursor.execute(
        "SELECT category FROM topics WHERE topic_id = %s",
        (topic_id,)
    )
    category_result = cursor.fetchone()

    if not category_result:
        return "Topic not found", 404

    cursor.execute(
        "SELECT quiz_questions.question_id, quiz_questions.question, "
        "quiz_questions.option_a, quiz_questions.option_b, "
        "quiz_questions.option_c, quiz_questions.option_d "
        "FROM quiz_questions "
        "JOIN topics "
        "ON quiz_questions.topic_id = topics.topic_id "
        "WHERE topics.category = %s "
        "ORDER BY RAND() LIMIT 5",
        (category_result[0],)
    )
    questions = cursor.fetchall()

    return render_template(
        "quiz.html",
        questions=questions,
        topic_id=topic_id,
        level=level
    )


# Check quiz answers and save the result.
@app.route("/submit_quiz", methods=["POST"])
def submit_quiz():
    user_id = session.get("user_id")

    if not user_id:
        return redirect("/welcome")

    topic_id = request.form.get("topic_id", "")
    level = request.form.get("level", session.get("level", "Beginner"))

    if level not in ["Beginner", "Intermediate", "Advanced"]:
        level = session.get("level", "Beginner")

    question_ids = request.form.getlist("question_ids")
    score = 0

    for question_id in question_ids:
        if not question_id.isdigit():
            continue

        answer = request.form.get("question_" + question_id)

        cursor.execute(
            "SELECT correct_option FROM quiz_questions "
            "WHERE question_id = %s",
            (int(question_id),)
        )
        correct = cursor.fetchone()

        if correct and answer == correct[0]:
            score += 1

    total = len(question_ids)

    if total > 0 and topic_id.isdigit():
        cursor.execute(
            "SELECT topic_id FROM topics WHERE topic_id = %s",
            (int(topic_id),)
        )
        valid_topic = cursor.fetchone()

        if valid_topic:
            cursor.execute(
                "INSERT INTO quiz_results "
                "(user_id, topic_id, score, total_questions, quiz_date) "
                "VALUES (%s, %s, %s, %s, CURDATE())",
                (user_id, int(topic_id), score, total)
            )
            db.commit()

    return render_template(
        "quiz_result.html",
        score=score,
        total=total,
        topic_id=topic_id,
        level=level
    )


# Add a topic to My Interests.
@app.route("/add_interest", methods=["POST"])
def add_interest():
    user_id = session.get("user_id")
    topic_id = request.form.get("topic_id", "")

    if not user_id:
        return redirect("/welcome")

    if not topic_id.isdigit():
        return redirect("/topics")

    cursor.execute(
        "SELECT topic_id FROM topics WHERE topic_id = %s",
        (int(topic_id),)
    )

    if not cursor.fetchone():
        return redirect("/topics")

    cursor.execute(
        "SELECT interest_id FROM interests "
        "WHERE user_id = %s AND topic_id = %s",
        (user_id, int(topic_id))
    )

    if not cursor.fetchone():
        cursor.execute(
            "INSERT INTO interests (user_id, topic_id, date_added) "
            "VALUES (%s, %s, CURDATE())",
            (user_id, int(topic_id))
        )
        db.commit()

    level = session.get("level", "Beginner")
    return redirect("/topic/" + topic_id + "?level=" + level)


# Display saved topics.
@app.route("/interests")
def interests():
    user_id = session.get("user_id")

    if not user_id:
        return redirect("/welcome")

    cursor.execute(
        "SELECT topics.topic_id, topics.title, "
        "topics.category, topics.description "
        "FROM interests "
        "JOIN topics ON interests.topic_id = topics.topic_id "
        "WHERE interests.user_id = %s "
        "ORDER BY interests.date_added DESC",
        (user_id,)
    )
    saved_topics = cursor.fetchall()

    return render_template(
        "interests.html",
        topics=saved_topics,
        level=get_level()
    )


# Display the ten most searched topics.
@app.route("/trending")
def trending():
    cursor.execute(
        "SELECT topics.topic_id, topics.title, topics.category, "
        "COUNT(search_history.search_id) AS search_count "
        "FROM search_history "
        "JOIN topics ON search_history.topic_id = topics.topic_id "
        "GROUP BY topics.topic_id, topics.title, topics.category "
        "ORDER BY search_count DESC LIMIT 10"
    )
    trending_topics = cursor.fetchall()

    return render_template(
        "trending.html",
        topics=trending_topics,
        level=get_level()
    )


# Display the user's learning statistics.
@app.route("/stats")
def stats():
    user_id = session.get("user_id")

    if not user_id:
        return redirect("/welcome")

    cursor.execute(
        "SELECT COUNT(*), "
        "AVG((score * 100.0) / total_questions) "
        "FROM quiz_results "
        "WHERE user_id = %s AND total_questions > 0",
        (user_id,)
    )
    quiz_data = cursor.fetchone()

    quizzes = quiz_data[0]
    average_score = quiz_data[1] or 0

    cursor.execute(
        "SELECT COUNT(*) FROM interests WHERE user_id = %s",
        (user_id,)
    )
    interests_count = cursor.fetchone()[0]

    cursor.execute(
        "SELECT COUNT(DISTINCT topic_id) FROM search_history "
        "WHERE user_id = %s",
        (user_id,)
    )
    topics_explored = cursor.fetchone()[0]

    return render_template(
        "stats.html",
        quizzes=quizzes,
        average_score=round(average_score, 1),
        interests_count=interests_count,
        topics_explored=topics_explored
    )


# Log out.
@app.route("/logout")
def logout():
    session.clear()
    return redirect("/welcome")


if __name__ == "__main__":
    app.run(debug=True)
