# Installation & Run Commands:

## 1. Set Up Virtual Environment:

Create virtual environment
python -m venv venv
Activate virtual environment
On Windows:
venv\Scripts\activate
On Mac/Linux:
source venv/bin/activate

## 2. Install dependencies:

pip install -r requirements.txt

## 3. Run the backend:

python main.py

## 4. Database Configuration:

Option A: SQLite (Recommended for Demo)

No setup required. The system will automatically create a local SQLite database file.
In main.py, ensure this line uses SQLite:
DATABASE_URL = "sqlite:///./demo.db"

Option B: MySQL (Production Setup)

1.  Install MySQL on your system
2.  Create database:
    mysql -u root -p
    CREATE DATABASE spinal_align_db;
    exit
3.  Create .env file in project root:
    DATABASE_URL=mysql+pymysql://root:YOUR_PASSWORD@localhost:3306/spinal_align_db

# Running the Application:

## 1. Start the Backend Server:

Make sure virtual environment is activated
python main.py

## 2. Access the Frontend

Open your web browser and navigate to:
http://localhost:8000

## 3. Stop the Server

Press Ctrl + C in the terminal to stop the backend server.

# Usage Instructions

1. Start the system: Run python main.py and open http://localhost:8000
2. Connect to backend: Click "Connect to Backend" in the dashboard
3. Start session: Click "Start Session" to begin data logging
4. Monitor pressure: View real-time pressure data on the 16-sensor grid
5. AI analysis: Use "Generate Clinical Summary" or "Suggest Brace Adjustments"
6. End session: Click "End Session" to stop logging and save data

# Hardware Integration

The system supports multiple hardware connection methods:

## MQTT (ESP32/IoT devices)

Broker: localhost:1883
Topic: spinal_align/sensors
Data format: {"sensors": [val1, val2, ..., val16], "timestamp": 12345}

## Serial (Arduino/ESP32 USB)

Baud rate: 115200
Auto-detection of Arduino/ESP32 devices
Data format: JSON string with sensor values

## HTTP POST (Alternative method)

curl -X POST http://localhost:8000/api/hardware/sensor-data \
-H "Content-Type: application/json" \
-d '{"sensors": [10,20,15,...], "device_id": "ESP32_01"}'

# AI Integration

The frontend includes Gemini API integration for generating clinical summaries and adjustment recommendations for now. To use AI features:

1. Get a Gemini API key from Google AI Studio
2. Replace YOUR_GEMINI_API_KEY_HERE in index.html

# Future Enhancements

1. Advanced AI models for continuous learning
2. Mobile app companion
3. Cloud deployment with multi-clinic support
4. Enhanced data analytics and reporting
5. Integration with hospital management systems
