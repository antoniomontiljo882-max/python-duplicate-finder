# 🗂️ Python Duplicate File Finder

A Python tool to scan folders and find real duplicate files using file size grouping and SHA-256 hashing.

The program can also move all detected duplicates into a separate folder automatically.

---

## 🚀 Why I built this

I had very large folders with thousands of images and videos from backups, WhatsApp exports and old data.

Manually cleaning this is not practical, so I built a tool that:

- Scans entire directory trees
- Groups files by size (fast pre-filter)
- Verifies duplicates using SHA-256 hashes
- Moves duplicates into a `__Duplicates__` folder safely

---

## 🧠 How it works

1. You select a folder
2. The program scans all subfolders
3. Files are grouped by file size
4. Only groups with the same size are hashed
5. Files with the same hash are real duplicates
6. Duplicates are displayed and moved into `__Duplicates__`
7. If a filename already exists, it is renamed automatically

---

## 🖥️ How to use

```bash
python find_duplicates.py
```

A folder selection dialog opens automatically. Select any folder and the scan starts.

No external dependencies — runs with Python standard library only.

---

## 📁 Project Structure
python-duplicate-finder/
├── find_duplicates.py    # main script
└── README.md

---

## 💡 What I Learned

- How to traverse directory trees recursively with `os.walk()`
- Why pre-filtering by file size before hashing improves performance
- How SHA-256 hashing works for reliable file comparison
- How to handle filename collisions when moving duplicates
- How to structure a script into focused, reusable functions

---

## 🔮 If I Continue This Project

- Add a dry-run mode (show duplicates without moving)
- Add a log file for moved files
- Replace Tkinter dialog with a CLI argument for the folder path
- Add unit tests for the hashing and grouping logic

## 📸 Screenshots

![Screenshot](Screenshots/Screenshot%202026-06-09%20173855.png)

![Screenshot](Screenshots/Screenshot%202026-06-09%20173929.png)

![Screenshot](Screenshots/Screenshot%202026-06-09%20173951.png)