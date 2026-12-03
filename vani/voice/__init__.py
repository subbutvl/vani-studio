"""Phase 2 voices: the voice helper process and the --recite command.

The Indic voice libraries need transformers 4.46, while the soundscape engines
need 5.x, so the voices run in a second process (helper.py). It is the same
Python (or the same VaniStudioCLI.exe) with the voice_libs folder put first on
sys.path; PyTorch and numpy are shared, not copied. client.py starts it and
talks to it with one JSON object per line.
"""
