from flask import Flask, request, jsonify, render_template, session, redirect, url_for
import os
import sqlite3
import fitz  # PyMuPDF
import requests
import json
from datetime import datetime, timedelta
import hashlib
import openai # type: ignore
from functools import wraps

app = Flask(__name__)
app.secret_key = os.urandom(24)  # Secure random key for sessions

# API Keys
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
GOOGLE_MAPS_API_KEY = os.getenv("GOOGLE_MAPS_API_KEY")

# Configure OpenAI
openai.api_key = OPENAI_API_KEY

# LPU Campus Coordinates
LPU_COORDINATES = {
    "latitude": 31.258189,
    "longitude": 75.707936
}

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

def init_db():
    conn = sqlite3.connect("campus_gpt.db")
    c = conn.cursor()
    
    # Users table with authentication
    c.execute('''CREATE TABLE IF NOT EXISTS users
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  email TEXT UNIQUE,
                  password TEXT,
                  name TEXT,
                  department TEXT,
                  year TEXT,
                  created_at DATETIME DEFAULT CURRENT_TIMESTAMP)''')
    
    # Chats table
    c.execute('''CREATE TABLE IF NOT EXISTS chats 
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, 
                  user_id INTEGER,
                  question TEXT, 
                  answer TEXT,
                  timestamp DATETIME DEFAULT CURRENT_TIMESTAMP)''')
    
    # User schedules table
    c.execute('''CREATE TABLE IF NOT EXISTS user_schedules
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  user_id INTEGER,
                  day TEXT,
                  subject TEXT,
                  time TEXT,
                  location TEXT,
                  FOREIGN KEY(user_id) REFERENCES users(id))''')
    
    # User events table
    c.execute('''CREATE TABLE IF NOT EXISTS user_events
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  user_id INTEGER,
                  title TEXT,
                  description TEXT,
                  event_date DATE,
                  event_time TEXT,
                  location TEXT,
                  reminder_sent BOOLEAN DEFAULT FALSE,
                  FOREIGN KEY(user_id) REFERENCES users(id))''')
    
    # Campus data table
    c.execute('''CREATE TABLE IF NOT EXISTS campus_data
                 (id INTEGER PRIMARY KEY,
                  type TEXT,
                  data TEXT)''')
    
    # Insert LPU campus data
    sample_data = [
        ('faculty', json.dumps({
            "cse_department": {
                "dr_ashok_kumar": "ashok.kumar@lpu.co.in - Head of CSE Department",
                "dr_priya_sharma": "priya.sharma@lpu.co.in - AI & Machine Learning",
                "prof_rajesh_verma": "rajesh.verma@lpu.co.in - Database Systems"
            },
            "math_department": {
                "dr_singh": "singh.math@lpu.co.in - Calculus & Algebra",
                "dr_meera_patel": "meera.patel@lpu.co.in - Discrete Mathematics"
            }
        })),
        ('locations', json.dumps({
            "academic_blocks": {
                "block_13": "Computer Science Department - Central Campus",
                "block_2": "Mathematics Department - Near Library", 
                "block_7": "Physics Department - Science Block",
                "block_15": "Computer Labs - Tech Zone"
            },
            "facilities": {
                "central_library": "Near Academic Block 1 - 8AM to 10PM",
                "university_cafeteria": "Central Campus - 7AM to 11PM",
                "sports_complex": "East Campus - Olympic-size pool, gym"
            }
        })),
        ('lpu_info', json.dumps({
            "about": "Lovely Professional University (LPU) is one of India's largest universities with over 30,000 students from 50+ countries. Spread across 600+ acres in Phagwara, Punjab.",
            "features": ["600+ Acre Campus", "30,000+ Students", "50+ Nationalities", "300+ Programs"]
        }))
    ]
    
    c.executemany("INSERT OR IGNORE INTO campus_data (id, type, data) VALUES (?, ?, ?)", 
                  [(i, data[0], data[1]) for i, data in enumerate(sample_data)])
    
    conn.commit()
    conn.close()

init_db()

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def verify_user(email, password):
    conn = sqlite3.connect("campus_gpt.db")
    c = conn.cursor()
    c.execute("SELECT id, name, department FROM users WHERE email = ? AND password = ?", 
              (email, hash_password(password)))
    user = c.fetchone()
    conn.close()
    return user

def create_user(email, password, name, department, year):
    conn = sqlite3.connect("campus_gpt.db")
    c = conn.cursor()
    try:
        c.execute("INSERT INTO users (email, password, name, department, year) VALUES (?, ?, ?, ?, ?)",
                  (email, hash_password(password), name, department, year))
        user_id = c.lastrowid
        conn.commit()
        return user_id
    except sqlite3.IntegrityError:
        return None
    finally:
        conn.close()

def save_user_schedule(user_id, schedule_data):
    conn = sqlite3.connect("campus_gpt.db")
    c = conn.cursor()
    
    # Clear existing schedule
    c.execute("DELETE FROM user_schedules WHERE user_id = ?", (user_id,))
    
    # Insert new schedule
    for day, classes in schedule_data.items():
        for class_info in classes:
            if class_info.strip():  # Skip empty entries
                parts = class_info.split('|')
                if len(parts) >= 3:
                    subject = parts[0].strip()
                    time = parts[1].strip()
                    location = parts[2].strip()
                    c.execute("INSERT INTO user_schedules (user_id, day, subject, time, location) VALUES (?, ?, ?, ?, ?)",
                              (user_id, day, subject, time, location))
    
    conn.commit()
    conn.close()

def get_user_schedule(user_id):
    conn = sqlite3.connect("campus_gpt.db")
    c = conn.cursor()
    c.execute("SELECT day, subject, time, location FROM user_schedules WHERE user_id = ? ORDER BY day, time", (user_id,))
    schedule = c.fetchall()
    conn.close()
    
    # Organize by day with better formatting
    organized = {}
    for day, subject, time, location in schedule:
        if day not in organized:
            organized[day] = []
        organized[day].append({
            "subject": subject.strip(),
            "time": time.strip(),
            "location": location.strip()
        })
    
    return organized

# Update the schedule display in dashboard
def format_schedule_for_display(schedule):
    """Format schedule for AI context"""
    if not schedule:
        return "No schedule uploaded yet."
    
    formatted = ""
    for day, classes in schedule.items():
        if classes:
            formatted += f"{day.title()}:\n"
            for cls in classes:
                formatted += f"  - {cls['subject']} at {cls['time']} ({cls['location']})\n"
    return formatted


def add_user_event(user_id, title, description, event_date, event_time, location):
    conn = sqlite3.connect("campus_gpt.db")
    c = conn.cursor()
    c.execute("INSERT INTO user_events (user_id, title, description, event_date, event_time, location) VALUES (?, ?, ?, ?, ?, ?)",
              (user_id, title, description, event_date, event_time, location))
    conn.commit()
    conn.close()

def get_upcoming_events(user_id, days=7):
    conn = sqlite3.connect("campus_gpt.db")
    c = conn.cursor()
    future_date = (datetime.now() + timedelta(days=days)).strftime('%Y-%m-%d')
    c.execute('''SELECT title, description, event_date, event_time, location 
                 FROM user_events 
                 WHERE user_id = ? AND event_date BETWEEN date('now') AND ? 
                 ORDER BY event_date, event_time''', 
              (user_id, future_date))
    events = c.fetchall()
    conn.close()
    return events

def get_todays_schedule(user_id):
    today = datetime.now().strftime('%A').lower()
    conn = sqlite3.connect("campus_gpt.db")
    c = conn.cursor()
    c.execute("SELECT subject, time, location FROM user_schedules WHERE user_id = ? AND LOWER(day) = ? ORDER BY time", 
              (user_id, today))
    schedule = c.fetchall()
    conn.close()
    return schedule

def get_ai_response(question, context="", user_context=None):
    """Use OpenAI API for intelligent responses"""
    try:
        system_prompt = f"""You are CampusGPT, a helpful AI assistant for Lovely Professional University (LPU). 
        
        USER CONTEXT: {user_context}
        
        You help students with:
        - LPU academic matters, schedules, courses, exams
        - Campus navigation, facilities, and locations  
        - Faculty and department information
        - Student events and activities
        - Course-related PDF content analysis
        - General educational topics (study tips, career guidance, learning strategies)
        - Academic planning and time management

        IMPORTANT: When the user asks about their schedule, ALWAYS reference their actual class schedule from the context above.
        
        Be friendly, informative, and provide practical advice. For LPU-specific questions, use accurate information about the university.
        For general educational questions, provide helpful guidance while maintaining academic focus."""

        user_prompt = f"Context: {context}\n\nQuestion: {question}\n\nPlease provide a helpful response as an educational assistant:"
        
        client = openai.OpenAI(api_key=OPENAI_API_KEY)
        response = client.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            max_tokens=500,
            temperature=0.7
        )
        
        return response.choices[0].message.content.strip()
        
    except Exception as e:
        print(f"OpenAI API Error: {e}")
        return get_fallback_response(question, user_context)

def get_fallback_response(question, user_context=None):
    """Enhanced fallback responses that use schedule data"""
    question_lower = question.lower()
    
    # Check if user has schedule data in context
    has_schedule = user_context and "Schedule:" in user_context
    
    if any(word in question_lower for word in ['schedule', 'timetable', 'class', 'today', 'tomorrow']):
        if has_schedule:
            # Extract schedule info from context
            if 'today' in question_lower:
                return "I can see your schedule! Check the 'My Schedule' section for details, or ask me specific questions like 'What classes do I have on Monday?'"
            else:
                return "I have access to your class schedule! You can ask me about specific days like 'What are my Monday classes?' or 'When is my Data Structures class?'"
        else:
            return "I can help you with your class schedule! Please upload your schedule first using the 'Upload Schedule' section, then ask me about your classes."
    
    elif any(word in question_lower for word in ['professor', 'faculty', 'teacher']):
        return "LPU Faculty Contacts:\nCSE: Dr Ashok Kumar, Dr Priya Sharma\nMath: Dr Singh, Dr Meera Patel\nVisit departments for direct contact."
    
    elif any(word in question_lower for word in ['library']):
        return "📚 LPU Central Library:\nHours: Mon-Sat 8AM-10PM, Sun 9AM-6PM\n15 books for 30 days, 24/7 digital access"
    
    elif any(word in question_lower for word in ['where is', 'location', 'block']):
        return "🗺️ LPU Navigation:\nMain Campus: Jalandhar-Delhi GT Road, Phagwara\nKey locations: Block 13 (CSE), Block 1 (Admin), Central Library"
    
    elif any(word in question_lower for word in ['exam', 'midterm', 'final']):
        return "📝 Exam schedules are typically announced by departments. Check the LPU student portal or contact your department for specific exam dates."
    
    elif any(word in question_lower for word in ['study', 'learn', 'education', 'career']):
        return "I can help with educational guidance! Feel free to ask about study techniques, career paths, or specific academic topics related to your courses."
    
    else:
        return f"I understand you're asking about: {question}. As an LPU assistant, I can help with academic schedules, campus navigation, faculty contacts, events, and educational guidance."

def chat_with_ai(question, context="", user_context=None):
    """Main AI response function - Enhanced to better use schedule data"""
    try:
        return get_ai_response(question, context, user_context)
    except Exception as e:
        return get_fallback_response(question, user_context)
    

# ---------------- Public AI (for non-authenticated users) ----------------
def get_public_ai_response(question):
    """Enhanced public AI responses"""
    try:
        system_prompt = """You are CampusGPT, a helpful AI assistant for Lovely Professional University (LPU). 
        
        You help prospective students, visitors, and the general public with:
        - LPU campus facilities, locations, and infrastructure
        - Academic programs, departments, and admission procedures  
        - Campus life, events, and student activities
        - General university information and statistics
        - Educational guidance and career information
        - Study tips and academic preparation advice

        Be friendly, informative, and encourage visitors to create accounts for personalized assistance with class schedules, PDF analysis, and event management."""

        client = openai.OpenAI(api_key=OPENAI_API_KEY)
        response = client.chat.completions.create(
            model="gpt-3.5-turbo",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": question}
            ],
            max_tokens=400,
            temperature=0.7
        )
        
        return response.choices[0].message.content.strip()
        
    except Exception as e:
        print(f"Public AI Error: {e}")
        return get_public_fallback_response(question)
    

    
def get_public_fallback_response(question):
    """Fallback for public queries"""
    question_lower = question.lower()
    
    if any(word in question_lower for word in ['about lpu', 'university', 'campus']):
        return "🏛️ Lovely Professional University (LPU) is one of India's largest universities with 600+ acres campus, 30,000+ students from 50+ countries, offering 300+ programs across various disciplines."
    
    elif any(word in question_lower for word in ['admission', 'apply', 'course']):
        return "📚 LPU offers 300+ programs in Engineering, Management, Arts, Sciences and more. Visit lpu.in for admission details or create an account for personalized guidance."
    
    elif any(word in question_lower for word in ['facility', 'library', 'hostel', 'sports']):
        return "🏊 LPU Facilities: Central Library, Olympic-size swimming pool, 25+ cafes, modern hostels, sports complex, healthcare center, and more."
    
    elif any(word in question_lower for word in ['location', 'where is', 'address']):
        return "📍 LPU is located on Jalandhar-Delhi GT Road in Phagwara, Punjab. The 600+ acre campus is easily accessible by road, rail, and air."
    
    elif any(word in question_lower for word in ['contact', 'email', 'phone']):
        return "📞 Contact LPU: Admission Helpline - +91-1824-517000, Email - admissions@lpu.co.in, Website - lpu.in"
    
    else:
        return f"I'd be happy to tell you about LPU! For detailed information about {question}, please visit lpu.in or create a free account for personalized assistance."


def get_fallback_response(question):
    """Fallback responses when OpenAI fails"""
    question_lower = question.lower()
    
    if any(word in question_lower for word in ['schedule', 'timetable', 'class']):
        return "I can help you with your class schedule! Please upload your schedule first using the 'Upload Schedule' section, then ask me about your classes."
    elif any(word in question_lower for word in ['professor', 'faculty']):
        return "LPU Faculty Contacts:\nCSE: Dr Ashok Kumar, Dr Priya Sharma\nMath: Dr Singh, Dr Meera Patel\nVisit departments for direct contact."
    elif any(word in question_lower for word in ['library']):
        return "📚 LPU Central Library:\nHours: Mon-Sat 8AM-10PM, Sun 9AM-6PM\n15 books for 30 days, 24/7 digital access"
    elif any(word in question_lower for word in ['where is', 'location']):
        return "🗺️ LPU Navigation:\nMain Campus: Jalandhar-Delhi GT Road, Phagwara\nKey locations: Block 13 (CSE), Block 1 (Admin), Central Library"
    else:
        return f"I understand you're asking about: {question}. As an LPU assistant, I can help with academic schedules, campus navigation, faculty contacts, and events."

def chat_with_ai(question, context="", user_context=None):
    """Main AI response function"""
    try:
        return get_ai_response(question, context, user_context)
    except Exception as e:
        return get_fallback_response(question)

def extract_text_from_pdf(pdf_file):
    """Extract text from PDF for course materials"""
    try:
        doc = fitz.open(stream=pdf_file.read(), filetype="pdf")
        text = ""
        for page in doc:
            text += page.get_text()
        return text[:3000]
    except Exception as e:
        return f"PDF processing error: {str(e)}"

def save_chat(user_id, question, answer):
    conn = sqlite3.connect("campus_gpt.db")
    c = conn.cursor()
    c.execute("INSERT INTO chats (user_id, question, answer) VALUES (?, ?, ?)", 
              (user_id, question, answer))
    conn.commit()
    conn.close()

# Routes
@app.route('/')
def index():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    return render_template('landing.html')  # New landing page

# Add public chat route for non-authenticated users
@app.route('/public-chat', methods=['POST'])
def public_chat():
    data = request.json
    question = data.get("question", "")

    if not question:
        return jsonify({"error": "Question is required"}), 400

    answer = get_public_ai_response(question)
    return jsonify({"answer": answer})

# Add route to serve landing page
@app.route('/landing')
def landing():
    return render_template('landing.html')

# Keep existing login route but add a parameter for coming from landing page
@app.route('/login')
def login_page():
    return render_template('login.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        
        user = verify_user(email, password)
        if user:
            session['user_id'] = user[0]
            session['user_name'] = user[1]
            session['user_department'] = user[2]
            return jsonify({"success": True, "message": "Login successful"})
        else:
            return jsonify({"success": False, "message": "Invalid credentials"})
    
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        name = request.form.get('name')
        department = request.form.get('department')
        year = request.form.get('year')
        
        user_id = create_user(email, password, name, department, year)
        if user_id:
            session['user_id'] = user_id
            session['user_name'] = name
            session['user_department'] = department
            return jsonify({"success": True, "message": "Registration successful"})
        else:
            return jsonify({"success": False, "message": "Email already exists"})
    
    return render_template('register.html')

@app.route('/dashboard')
@login_required
def dashboard():
    user_id = session['user_id']
    
    # Get reminders
    todays_schedule = get_todays_schedule(user_id)
    upcoming_events = get_upcoming_events(user_id)
    
    reminders = []
    if todays_schedule:
        reminders.append("📚 You have classes today! Check your schedule.")
    
    if upcoming_events:
        reminders.append(f"🎉 You have {len(upcoming_events)} upcoming events!")
    
    return render_template('dashboard.html', 
                         user_name=session['user_name'],
                         department=session['user_department'],
                         reminders=reminders)

@app.route('/chat', methods=['POST'])
@login_required
def chat():
    user_id = session['user_id']
    data = request.json
    question = data.get("question", "")

    if not question:
        return jsonify({"error": "Question is required"}), 400

    # Get user context for personalization - Enhanced format
    user_schedule = get_user_schedule(user_id)
    
    # Create more detailed user context
    schedule_summary = ""
    if user_schedule:
        schedule_summary = "Student's Class Schedule:\n"
        for day, classes in user_schedule.items():
            if classes:  # Only include days with classes
                schedule_summary += f"{day.title()}: "
                class_list = []
                for cls in classes:
                    class_list.append(cls.split('|')[0].strip())  # Just subject names
                schedule_summary += ", ".join(class_list) + "\n"
    
    user_context = f"""
    Student Profile: {session['user_name']}, {session['user_department']}, {session.get('year', 'Unknown Year')}
    {schedule_summary}
    Current Date: {datetime.now().strftime('%A, %B %d, %Y')}
    """

    answer = chat_with_ai(question, user_context=user_context)
    save_chat(user_id, question, answer)
    
    return jsonify({"answer": answer})


@app.route('/upload-schedule', methods=['POST'])
@login_required
def upload_schedule():
    user_id = session['user_id']
    schedule_data = request.json
    
    try:
        save_user_schedule(user_id, schedule_data)
        return jsonify({"success": True, "message": "Schedule uploaded successfully"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})

@app.route('/get-schedule')
@login_required
def get_schedule():
    user_id = session['user_id']
    schedule = get_user_schedule(user_id)
    return jsonify(schedule)

@app.route('/add-event', methods=['POST'])
@login_required
def add_event():
    user_id = session['user_id']
    data = request.json
    
    add_user_event(user_id, 
                   data.get('title'), 
                   data.get('description'), 
                   data.get('date'), 
                   data.get('time'), 
                   data.get('location'))
    
    return jsonify({"success": True, "message": "Event added successfully"})

@app.route('/get-events')
@login_required
def get_events():
    user_id = session['user_id']
    events = get_upcoming_events(user_id)
    events_list = []
    for title, desc, date, time, location in events:
        events_list.append({
            "title": title,
            "description": desc,
            "date": date,
            "time": time,
            "location": location
        })
    return jsonify(events_list)

@app.route('/upload-notes', methods=['POST'])
@login_required
def upload_notes():
    if 'file' not in request.files:
        return jsonify({"error": "File is required"}), 400
    
    file = request.files['file']
    question = request.form.get('question', 'Explain this content')
    user_id = session['user_id']
    
    if file.filename == '':
        return jsonify({"error": "No file selected"}), 400
    
    if file and file.filename.lower().endswith('.pdf'):
        text = extract_text_from_pdf(file)
        user_context = f"Student: {session['user_name']}, Department: {session['user_department']}"
        response = chat_with_ai(question, text, user_context)
        save_chat(user_id, f"PDF Question: {question}", response)
        return jsonify({"answer": response})
    else:
        return jsonify({"error": "Only PDF files supported"}), 400

@app.route('/get-reminders')
@login_required
def get_reminders():
    user_id = session['user_id']
    reminders = []
    
    # Today's classes - Enhanced with actual class names
    todays_classes = get_todays_schedule(user_id)
    if todays_classes:
        class_details = []
        for subject, time, location in todays_classes:
            class_details.append(f"{subject} at {time}")
        
        if class_details:
            reminders.append(f"📚 Today's classes: {', '.join(class_details)}")
    
    # Upcoming events (next 3 days) - Enhanced formatting
    upcoming = get_upcoming_events(user_id, days=3)
    for title, desc, date, time, location in upcoming:
        event_date = datetime.strptime(date, '%Y-%m-%d')
        today = datetime.now().date()
        days_until = (event_date.date() - today).days
        
        if days_until == 0:
            reminders.append(f"🎉 Today: {title} at {time}")
        elif days_until == 1:
            reminders.append(f"🎉 Tomorrow: {title} at {time}")
        else:
            reminders.append(f"🎉 In {days_until} days: {title} on {date}")
    
    # Study reminders based on schedule
    user_schedule = get_user_schedule(user_id)
    if user_schedule:
        # Check if tomorrow has classes
        tomorrow = (datetime.now() + timedelta(days=1)).strftime('%A').lower()
        if tomorrow in user_schedule and user_schedule[tomorrow]:
            reminders.append(f"📖 Remember to prepare for tomorrow's classes")
    
    return jsonify({"reminders": reminders})


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)