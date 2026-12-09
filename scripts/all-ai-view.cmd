@echo off
rem all-ai 即時儀表板（不會多開黑色視窗）。加 --no-top 可取消置頂。
start "" "C:\Users\Gary\.venvs\all-ai\Scripts\pythonw.exe" -m all_ai.view %*
