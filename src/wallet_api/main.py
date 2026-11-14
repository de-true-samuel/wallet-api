from fastapi import FastAPI

app = FastAPI(title="Wallet API")

@app.get("/health")
def check_health():
    return {"status": "ok"}