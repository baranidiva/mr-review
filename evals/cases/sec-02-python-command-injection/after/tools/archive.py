import subprocess

from flask import Flask, request

app = Flask(__name__)


@app.post("/archive")
def archive():
    folder = request.json["folder"]
    name = request.json["name"]
    subprocess.run(f"tar -czf /backups/{name}.tgz {folder}", shell=True, check=True)
    return {"archive": f"{name}.tgz"}
