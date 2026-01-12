# python-duplicate-finder
# 🗂️ Python Duplicate File Finder

A Python tool to scan folders and **find real duplicate files** using file size grouping and SHA-256 hashing.

The program can also **move all detected duplicates into a separate folder** automatically.

---

## 🚀 Why I built this

I had very large folders with **thousands of images and videos** from backups, WhatsApp exports and old data.

Manually cleaning this is not practical, so I built a tool that:

- Scans entire directory trees
- Groups files by size (fast pre-filter)
- Verifies duplicates using **SHA-256 hashes**
- Moves duplicates into a `__Duplicates__` folder safely

---

## 🧠 How it works

1. You select a folder
2. The program scans all subfolders
3. Files are grouped by **file size**
4. Only groups with the same size are hashed
5. Files with the same hash are **real duplicates**
6. Duplicates are displayed and then moved into: __Duplicates__

7. 
If a filename already exists, the file is renamed automatically.

---

## 🖥️ How to use

### Run with Python

```bash
python find_duplicates.py>
