import os

# app.main builds its LLM from the environment on import; unit tests must never reach a real model.
os.environ["TC_LLM_PROVIDER"] = "fake"
