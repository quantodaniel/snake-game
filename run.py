import subprocess
import sys
import os

# Check if the user provided the folder name
if len(sys.argv) < 2:
    print("Error: You must provide the target folder name.")
    print("Usage: python run.py <folder_name>")
    print("Example: python run.py gemini")
    sys.exit(1)

target_folder = sys.argv[1]

# Get the absolute path of the root folder (where run.py is located)
base_dir = os.path.abspath(os.path.dirname(__file__))
target_folder_path = os.path.join(base_dir, target_folder)

# Check if the target folder exists
if not os.path.isdir(target_folder_path):
    print(f"Error: Directory '{target_folder}' not found.")
    sys.exit(1)

# Find the correct absolute path for the Python executable inside the venv
if os.name == 'nt':  # Windows
    python_exe = os.path.join(base_dir, "venv", "Scripts", "python.exe")
else:  # Mac / Linux
    python_exe = os.path.join(base_dir, "venv", "bin", "python")

# --- AUTO-INSTALLATION STEP ---
requirements_path = os.path.join(base_dir, "requirements.txt")

if os.path.exists(requirements_path):
    print("📦 Checking/Installing dependencies from requirements.txt...")
    # Run pip install and wait for it to finish before proceeding
    subprocess.run([python_exe, "-m", "pip", "install", "-r", requirements_path], check=True)
    print("✅ Dependencies ready!\n")
else:
    print("⚠️ requirements.txt not found in root. Skipping installation...\n")
# ------------------------------

print(f"🚀 Starting environment for the LLM: {target_folder.upper()}")
print("Backend (FastAPI) running on: http://localhost:8000")
print("Frontend (HTML) running on: http://localhost:3000\n")

# Process 1: Start Uvicorn (Backend)
backend = subprocess.Popen(
    [python_exe, "-m", "uvicorn", "main:app", "--reload", "--port", "8000"], 
    cwd=target_folder_path
)

# Process 2: Start HTTP Server (Frontend)
frontend = subprocess.Popen(
    [python_exe, "-m", "http.server", "3000"], 
    cwd=target_folder_path
)

try:
    # Keep the script running until Ctrl+C is pressed
    backend.wait()
    frontend.wait()
except KeyboardInterrupt:
    print("\n🛑 Shutting down servers...")
    backend.terminate()
    frontend.terminate()
    print("Environment terminated successfully.")