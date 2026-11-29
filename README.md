# Q-LENS AI – All-in-One Quality & Ballooning System

Includes:
- **Quality Standard Tolerances (ISO 2768-1, ISO 2768-2, ISO 286-1/2 IT grades & fits, Bilateral/Unilateral/Limit):** Full tolerance import & resolution engine while protecting explicit/limit tolerances.
- **Quantity Multiplier (`2X` / `3x` / `4×`):** Captures `2X` / `3x` before dimensions, GD&T, threads, chamfers, or notes as `quantity` (`qty`) and displays/exports it cleanly.
- **Connected Balloon Box + Leader Line + Colored Border:** Draws a colored border rectangle around each captured dimension, a crisp leader line connecting the dimension box to the hollow border-only numbered balloon circle (`1, 2, 3...`), and sequential numbering for all dimensions and drawing notes.
- **Drag-to-Crop Auto-OCR Capture:** Drag/select any missed dimension or note directly on the drawing sheet to automatically run OCR on that exact cropped region and append it to the ballooned list.
- **Full-Screen Balloon Window + Ballooned PDF:** Big fit-screen ballooning window with live ballooned drawing preview, drag/move balloons, and Ballooned Drawing PDF export.
- **Smart Template Scanner & Inspection Plan Generator:** Scans your uploaded `.xlsx` inspection plan template, reads its column headings and metadata placeholders, matches system fields automatically, and fills all rows & inspection plan data into your template format.

## Windows setup / run
1. Open PowerShell inside this `qlens-ai` folder.
2. Run:
   ```powershell
   cd backend
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   cd ..\frontend
   npm install
   npm run build
   cd ..\backend
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
3. Open http://127.0.0.1:8000 and sign in (`admin` / `admin12345`).
