import os
import tkinter
from tkinter import filedialog
import hashlib
import shutil

os.system('cls' if os.name == 'nt' else 'clear')

def red(text):
    return f"\033[31m{text}\033[0m"

def green(text):
    return f"\033[32m{text}\033[0m"

def yellow(text):
    return f"\033[33m{text}\033[0m"

def blue(text):
    return f"\033[34m{text}\033[0m"





"""
This function is printing the current working directory and and shows me the amount of folders and files.
Furthermore he is able to show your all files with the exact amount of bytes.
"""

def find_duplicates(folder):
    
    folder_amount = 0
    files_amount = 0
    print('Current working directory',red(folder))
    for path, dirs, files in os.walk(folder):
        folder_amount += len(dirs)
        files_amount += len(files)
    
    print(f'Total subfolder: {folder_amount}')
    print(f'Total files: {files_amount}')
    input(yellow('\nShow me all files: \n'))



    
    for path, dirs, files in os.walk(folder):
            print('\ncurrent path/folder: ', red(path), '\n')
            for file in files:
                file_path = os.path.join(path, file)
                file_bytes = os.path.getsize(file_path)
                print(green('File: '), f'{file:<60}', blue('Size: '), f'{file_bytes:<12}', blue('bytes'))
    
    choose = input(yellow('\n1 = Show only true duplicates\n2 = Show sizegroups first\nChoose: '))
    if choose == '1':
         definite_duplicates(return_size_map(folder), folder)
    else:
         definite_duplicates(show_size_map(folder), folder)




"""
This function generates a dictionary with all files who have the same amount of bytes and
prints and returns it.
"""
         
def show_size_map(folder):
     size_map = {}
     print(red(f'\nDuplicates found in {folder}'))
     for path, dirs, files in os.walk(folder):
          
          for file in files:
               file_path = os.path.join(path, file)
               file_bytes = os.path.getsize(file_path)

               if file_bytes not in size_map:
                    size_map[file_bytes] = []
               size_map[file_bytes].append(file_path)

     for key, file in size_map.items():
          if len(file) > 1:
               print(blue(f'Size: '),f'{key} bytes')
               for f in file:
                    print(" ", f)
               print()
     print(red('\nMeasuret in bytes\n'))
     
     input(yellow('Show real duplicates: '))
     return size_map




"""
This function does the same thing like show_size_map() but only returns it.
"""

def return_size_map(folder):
     size_map = {}
     for path, dirs, files in os.walk(folder):
          
          for file in files:
               file_path = os.path.join(path, file)
               file_bytes = os.path.getsize(file_path)

               if file_bytes not in size_map:
                    size_map[file_bytes] = []
               size_map[file_bytes].append(file_path)
     return size_map



"""
Our hash generator.
"""

def hash_file(path, chunk_size=1024 * 1024):
     
     sha = hashlib.sha256()
     with open(path, "rb") as f:
          while True:
               chunk = f.read(chunk_size)
               if not chunk:
                    break
               sha.update(chunk)
    
     return sha.hexdigest()



"""
In this function we are outsourcing the real duplicates with hash_file().
"""

def definite_duplicates(size_map, folder):
     hash_map = {}
     for key, file in size_map.items():
               if len(file) > 1:
                    for f in file:
                         h = hash_file(f)
                         if h not in hash_map:
                              hash_map[h] = []
                         hash_map[h].append(f)

     group_number = 1
     for key, file in hash_map.items():
          if len(file) > 1:
               print(red(f"\n=== Duplicate group {group_number} ==="))
               for f in file:
                    print(blue(f))
               group_number += 1
     
     input(yellow('\nMove duplicates to a new folder: \n'))
     move_duplicates(hash_map, folder)
     
     
"""
Here we are moving all duplicates to a new folder.
"""

def move_duplicates(hash_map, base_folder):
     new_folder = os.path.join(base_folder, "__Duplicates__")
     os.makedirs(new_folder, exist_ok=True)

     total_moved = 0

     for hash_value, files in hash_map.items():
          if len(files) > 1:
               for f in files:
                    filename = os.path.basename(f)
                    target = os.path.join(new_folder, filename)

                    i = 1
                    while os.path.exists(target):
                         name, ext = os.path.splitext(filename)
                         target = os.path.join(new_folder, f"{name}_{i}{ext}")
                         i += 1

                    shutil.move(f, target)
                    print(green(f"Moved: {f} into {target}"))
                    total_moved += 1
     print(yellow(f"\nDone. Moved {total_moved} files  into:"))
     print(blue(new_folder))




find_duplicates(filedialog.askdirectory())



     
     

              
    
