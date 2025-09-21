import asyncio
import json
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional
import random
import uuid
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Depends, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from pydantic import BaseModel
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, Text, Boolean, JSON, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session, relationship
from sqlalchemy.sql import func
import os
from dotenv import load_dotenv
import paho.mqtt.client as mqtt
import serial
import serial.tools.list_ports

load_dotenv()
BASE_DIR = Path(__file__).resolve().parent

# Database Configuration (same as before)
DATABASE_URL = os.getenv("DATABASE_URL", "mysql+pymysql://root:password@localhost:3306/spinal_align_db")
engine = create_engine(DATABASE_URL, echo=False)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# Database Models (same as previous)
class User(Base):
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True)
    username = Column(String(100), unique=True, index=True)
    full_name = Column(String(200))
    role = Column(String(50), default="clinician")
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    sessions = relationship("Session", back_populates="clinician")

class Patient(Base):
    __tablename__ = "patients"
    
    id = Column(Integer, primary_key=True, index=True)
    patient_id = Column(String(100), unique=True, index=True)
    full_name = Column(String(200), nullable=False)
    age = Column(Integer)
    diagnosis = Column(String(200))
    brace_type = Column(String(100))
    height = Column(Float)
    weight = Column(Float)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    
    sessions = relationship("Session", back_populates="patient")

class Session(Base):
    __tablename__ = "sessions"
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String(100), unique=True, index=True)
    patient_id = Column(Integer, ForeignKey("patients.id"))
    clinician_id = Column(Integer, ForeignKey("users.id"), default=1)
    
    session_type = Column(String(50), default="fitting")
    notes = Column(Text)
    duration_seconds = Column(Integer, default=0)
    
    peak_pressure = Column(Float, default=0.0)
    avg_pressure = Column(Float, default=0.0)
    total_samples = Column(Integer, default=0)
    
    ai_summary = Column(Text)
    ai_adjustments = Column(Text)
    
    is_active = Column(Boolean, default=False)
    started_at = Column(DateTime(timezone=True), server_default=func.now())
    ended_at = Column(DateTime(timezone=True))
    
    patient = relationship("Patient", back_populates="sessions")
    clinician = relationship("User", back_populates="sessions")
    sensor_data = relationship("SensorData", back_populates="session")

class SensorData(Base):
    __tablename__ = "sensor_data"
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("sessions.id"))
    
    sensor_values = Column(JSON)  # Array of 16 values
    total_force = Column(Float)
    peak_pressure = Column(Float)
    avg_pressure = Column(Float)
    
    # Hardware metadata
    hardware_timestamp = Column(BigInteger)  # From ESP32
    signal_quality = Column(Float, default=100.0)  # Signal strength indicator
    
    recorded_at = Column(DateTime(timezone=True), server_default=func.now())
    
    session = relationship("Session", back_populates="sensor_data")

# Pydantic Models for Hardware Data
class HardwareSensorData(BaseModel):
    """Model for incoming hardware sensor data"""
    sensors: List[float]  # 16 sensor values from hardware
    timestamp: Optional[int] = None  # Hardware timestamp
    device_id: Optional[str] = "ESP32_01"
    signal_quality: Optional[float] = 100.0

class SessionCreate(BaseModel):
    patient_id: Optional[int] = None
    patient_name: str = "Demo User"
    session_type: str = "fitting"
    notes: Optional[str] = None

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def create_tables():
    Base.metadata.create_all(bind=engine)

# FastAPI App
app = FastAPI(
    title="SpinalAlign Hardware-Integrated Backend",
    description="Real-time spinal brace pressure monitoring with hardware integration"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve static files (for human back image)
app.mount("/static", StaticFiles(directory="static"), name="static")

# Hardware Integration Classes
class HardwareManager:
    """Manages hardware connections (MQTT, Serial, HTTP)"""
    
    def __init__(self):
        self.mqtt_client = None
        self.serial_connection = None
        self.latest_data = None
        self.is_demo_mode = True  # Set to False when hardware is connected
        
    def setup_mqtt(self, broker_host="localhost", port=1883, topic="spinal_align/sensors"):
        """Setup MQTT connection for ESP32 data"""
        try:
            self.mqtt_client = mqtt.Client()
            self.mqtt_client.on_connect = self._on_mqtt_connect
            self.mqtt_client.on_message = self._on_mqtt_message
            self.mqtt_client.connect(broker_host, port, 60)
            self.mqtt_client.subscribe(topic)
            self.mqtt_client.loop_start()
            self.is_demo_mode = False
            print(f"MQTT connected to {broker_host}:{port}, topic: {topic}")
            return True
        except Exception as e:
            print(f"MQTT connection failed: {e}")
            return False
    
    def setup_serial(self, port=None, baudrate=115200):
        """Setup serial connection for Arduino/ESP32"""
        try:
            if not port:
                # Auto-detect serial port
                ports = serial.tools.list_ports.comports()
                for p in ports:
                    if "Arduino" in p.description or "ESP32" in p.description or "USB" in p.description:
                        port = p.device
                        break
            
            if port:
                self.serial_connection = serial.Serial(port, baudrate, timeout=1)
                self.is_demo_mode = False
                print(f"Serial connected to {port} at {baudrate} baud")
                return True
        except Exception as e:
            print(f"Serial connection failed: {e}")
        return False
    
    def _on_mqtt_connect(self, client, userdata, flags, rc):
        print(f"MQTT Connected with result code {rc}")
    
    def _on_mqtt_message(self, client, userdata, msg):
        """Handle incoming MQTT sensor data"""
        try:
            data = json.loads(msg.payload.decode())
            self.latest_data = self._process_hardware_data(data)
        except Exception as e:
            print(f"MQTT message processing error: {e}")
    
    def read_serial_data(self):
        """Read data from serial connection"""
        if not self.serial_connection:
            return None
        
        try:
            if self.serial_connection.in_waiting:
                line = self.serial_connection.readline().decode().strip()
                data = json.loads(line)
                return self._process_hardware_data(data)
        except Exception as e:
            print(f"Serial data reading error: {e}")
        return None
    
    def _process_hardware_data(self, raw_data):
        """Process and validate hardware data"""
        try:
            # Expected format from ESP32: {"sensors": [val1, val2, ...], "timestamp": 12345}
            sensors = raw_data.get("sensors", [])
            
            # Validate 16 sensors
            if len(sensors) != 16:
                print(f"Invalid sensor count: {len(sensors)}, expected 16")
                return None
            
            # Convert to integers and validate range
            processed_sensors = []
            for val in sensors:
                # Assuming hardware sends values in range 0-1023 (10-bit ADC)
                # Convert to pressure values 0-100 kPa
                pressure_kpa = int((float(val) / 1023.0) * 100)
                processed_sensors.append(max(0, min(100, pressure_kpa)))
            
            return {
                "sensors": processed_sensors,
                "total_force": sum(processed_sensors),
                "peak_pressure": max(processed_sensors),
                "avg_pressure": round(sum(processed_sensors) / 16, 1),
                "timestamp": int(datetime.now().timestamp() * 1000),
                "hardware_timestamp": raw_data.get("timestamp"),
                "signal_quality": raw_data.get("signal_quality", 100.0)
            }
            
        except Exception as e:
            print(f"Hardware data processing error: {e}")
            return None
    
    def get_latest_sensor_data(self):
        """Get latest sensor data (hardware or demo)"""
        if self.is_demo_mode:
            return self._generate_demo_data()
        
        # Try to get real hardware data
        hardware_data = None
        
        # Check serial data first
        if self.serial_connection:
            hardware_data = self.read_serial_data()
        
        # Use latest MQTT data if no new serial data
        if not hardware_data and self.latest_data:
            hardware_data = self.latest_data
            self.latest_data = None  # Clear to avoid reusing old data
        
        # Fallback to demo data if no hardware data
        return hardware_data or self._generate_demo_data()
    
    def _generate_demo_data(self):
        """Generate demo data (same as before but marked as demo)"""
        base_values = [8] * 16
        
        for i in range(4):
            base_values[i] = 25 + random.uniform(0, 20)
        
        high_pressure_sensors = [4, 7, 8, 11]
        for i in high_pressure_sensors:
            base_values[i] = 35 + random.uniform(0, 25)
        
        if random.random() < 0.08:
            spike_sensor = random.randint(0, 15)
            base_values[spike_sensor] += 40 + random.uniform(0, 25)
        
        for i in range(16):
            noise = random.uniform(-0.12, 0.12) * base_values[i]
            base_values[i] = max(0, base_values[i] + noise)
        
        sensors = [round(val) for val in base_values]
        
        return {
            "sensors": sensors,
            "total_force": sum(sensors),
            "peak_pressure": max(sensors),
            "avg_pressure": round(sum(sensors) / 16, 1),
            "timestamp": int(datetime.now().timestamp() * 1000),
            "is_demo": True
        }

# Initialize hardware manager
hardware_manager = HardwareManager()

# Connection Manager
class ConnectionManager:
    def __init__(self):
        self.active_connections: List[WebSocket] = []
        self.current_session_id: Optional[int] = None
        self.is_recording: bool = False

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)
        print(f"WebSocket connected. Total: {len(self.active_connections)}")

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: str):
        disconnected = []
        for connection in self.active_connections:
            try:
                await connection.send_text(message)
            except Exception:
                disconnected.append(connection)
        
        for conn in disconnected:
            self.disconnect(conn)

    def start_recording(self, session_id: int):
        self.current_session_id = session_id
        self.is_recording = True

    def stop_recording(self):
        self.current_session_id = None
        self.is_recording = False

manager = ConnectionManager()

async def store_sensor_frame(db: Session, session_id: int, frame_data: Dict):
    """Store sensor frame in database"""
    try:
        sensor_record = SensorData(
            session_id=session_id,
            sensor_values=frame_data["sensors"],
            total_force=frame_data["total_force"],
            peak_pressure=frame_data["peak_pressure"],
            avg_pressure=frame_data["avg_pressure"],
            hardware_timestamp=frame_data.get("hardware_timestamp"),
            signal_quality=frame_data.get("signal_quality", 100.0)
        )
        
        db.add(sensor_record)
        db.commit()
        
        # Update session statistics
        session = db.query(Session).filter(Session.id == session_id).first()
        if session:
            session.total_samples += 1
            session.peak_pressure = max(session.peak_pressure or 0, frame_data["peak_pressure"])
            
            all_data = db.query(SensorData).filter(SensorData.session_id == session_id).all()
            if all_data:
                session.avg_pressure = sum(d.avg_pressure for d in all_data) / len(all_data)
            
            db.commit()
            
    except Exception as e:
        print(f"Error storing sensor frame: {e}")
        db.rollback()

# Hardware data streaming loop
async def hardware_data_stream():
    """Continuously get data from hardware and broadcast"""
    while True:
        try:
            # Get data from hardware (or demo)
            frame_data = hardware_manager.get_latest_sensor_data()
            
            if frame_data:
                # Add metadata
                frame_data["data_source"] = "demo" if frame_data.get("is_demo") else "hardware"
                
                # Broadcast to WebSocket clients
                await manager.broadcast(json.dumps({
                    "type": "sensor_frame",
                    "data": frame_data
                }))
                
                # Store in database if recording
                if manager.is_recording and manager.current_session_id:
                    db = SessionLocal()
                    try:
                        await store_sensor_frame(db, manager.current_session_id, frame_data)
                    finally:
                        db.close()
            
            # 40ms delay = 25 FPS
            await asyncio.sleep(0.04)
            
        except Exception as e:
            print(f"Error in hardware stream: {e}")
            await asyncio.sleep(1)

# API Endpoints

@app.get("/", tags=["System"])
async def serve_frontend():
    """Serve the main HTML file"""
    html_file = BASE_DIR / "index.html"
    if html_file.exists():
        return FileResponse(html_file)
    else:
        return {"message": "Place your index.html file in the same directory as main.py"}

@app.get("/api/health", tags=["System"])
async def health_check():
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "active_connections": len(manager.active_connections),
        "recording": manager.is_recording,
        "hardware_connected": not hardware_manager.is_demo_mode,
        "data_source": "demo" if hardware_manager.is_demo_mode else "hardware"
    }

# Hardware Integration Endpoints
@app.post("/api/hardware/connect", tags=["Hardware"])
async def connect_hardware(connection_type: str = "auto"):
    """Connect to hardware sensors"""
    success = False
    message = ""
    
    if connection_type == "mqtt":
        success = hardware_manager.setup_mqtt()
        message = "MQTT connection attempted"
    elif connection_type == "serial":
        success = hardware_manager.setup_serial()
        message = "Serial connection attempted"
    elif connection_type == "auto":
        # Try both methods
        if hardware_manager.setup_mqtt() or hardware_manager.setup_serial():
            success = True
            message = "Hardware connection established"
        else:
            message = "No hardware found, using demo mode"
    
    return {
        "success": success,
        "message": message,
        "demo_mode": hardware_manager.is_demo_mode
    }

@app.post("/api/hardware/sensor-data", tags=["Hardware"])
async def receive_sensor_data(sensor_data: HardwareSensorData):
    """Receive sensor data via HTTP POST (alternative to MQTT/Serial)"""
    try:
        # Process the hardware data
        processed_data = {
            "sensors": [int(val) for val in sensor_data.sensors],
            "total_force": sum(sensor_data.sensors),
            "peak_pressure": max(sensor_data.sensors),
            "avg_pressure": round(sum(sensor_data.sensors) / 16, 1),
            "timestamp": sensor_data.timestamp or int(datetime.now().timestamp() * 1000),
            "hardware_timestamp": sensor_data.timestamp,
            "signal_quality": sensor_data.signal_quality,
            "device_id": sensor_data.device_id
        }
        
        # Update hardware manager
        hardware_manager.latest_data = processed_data
        hardware_manager.is_demo_mode = False
        
        return {"status": "success", "message": "Sensor data received"}
        
    except Exception as e:
        return {"status": "error", "message": f"Error processing sensor data: {str(e)}"}

# Session Management (same as before but updated)
@app.post("/api/sessions/start", tags=["Session Management"])
async def start_session(session_data: SessionCreate, db: Session = Depends(get_db)):
    """Start a new measurement session"""
    
    demo_patient = db.query(Patient).filter(Patient.patient_id == "DEMO_001").first()
    if not demo_patient:
        demo_patient = Patient(
            patient_id="DEMO_001",
            full_name=session_data.patient_name,
            age=16,
            diagnosis="Adolescent Idiopathic Scoliosis",
            brace_type="TLSO",
            height=165.0,
            weight=55.0
        )
        db.add(demo_patient)
        db.commit()
        db.refresh(demo_patient)
    
    session_id = f"SES_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{random.randint(1000, 9999)}"
    
    new_session = Session(
        session_id=session_id,
        patient_id=demo_patient.id,
        session_type=session_data.session_type,
        notes=session_data.notes,
        is_active=True
    )
    
    db.add(new_session)
    db.commit()
    db.refresh(new_session)
    
    manager.start_recording(new_session.id)
    
    return {
        "status": "success",
        "session_id": new_session.id,
        "session_identifier": session_id,
        "patient": {
            "name": demo_patient.full_name,
            "id": demo_patient.patient_id,
            "diagnosis": demo_patient.diagnosis
        },
        "started_at": new_session.started_at.isoformat(),
        "hardware_connected": not hardware_manager.is_demo_mode
    }

# WebSocket endpoint
@app.websocket("/ws/sensor-stream")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket endpoint for real-time sensor data"""
    await manager.connect(websocket)
    try:
        while True:
            try:
                message = await asyncio.wait_for(websocket.receive_text(), timeout=1.0)
                data = json.loads(message)
                
                if data.get("command") == "start_recording" and data.get("session_id"):
                    manager.start_recording(data["session_id"])
                elif data.get("command") == "stop_recording":
                    manager.stop_recording()
                elif data.get("command") == "connect_hardware":
                    await connect_hardware(data.get("type", "auto"))
                    
            except asyncio.TimeoutError:
                pass
            except Exception as e:
                print(f"WebSocket message error: {e}")
                break
                
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(websocket)

# Startup event
@app.on_event("startup")
async def startup_event():
    print("🚀 Starting SpinalAlign Hardware-Integrated Backend...")
    print("📊 Creating database tables...")
    create_tables()
    
    # Try to connect to hardware automatically
    print("🔌 Attempting hardware connection...")
    if hardware_manager.setup_mqtt() or hardware_manager.setup_serial():
        print("✅ Hardware connected successfully!")
    else:
        print("⚠️  No hardware found, running in demo mode")
    
    print("🔄 Starting sensor data stream...")
    asyncio.create_task(hardware_data_stream())
    print("✅ Backend ready!")

if __name__ == "__main__":
    print("🏥 SpinalAlign - Hardware-Integrated Backend")
    print("📡 Supports: MQTT, Serial, HTTP POST for sensor data")
    print("🖼️  Remember to add human back image to /static/human_back.jpg")
    uvicorn.run(app, host="0.0.0.0", port=8000)