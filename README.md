# Platzmacher

Findet doppelte Dateien aller Art (Bilder, Videos, Musik, Dokumente und alles andere) in einem Ordner samt allen Unterordnern, zeigt, wo sie liegen, und räumt sie sicher auf.

![Platzmacher](Screenshots/platzmacher-v2.png)

## Starten

Doppelklick auf `Platzmacher starten.bat`, oder:

```powershell
py Platzmacher.pyw
```

Benötigt Windows und Python 3.12 oder neuer, sonst nichts.

## Bedienung

1. **Ordner wählen.** Ein Ladebalken zeigt Fortschritt und geschätzte Restzeit. Die Suche verändert nichts.
2. **Links** stehen die Ordner. Jede Zahl zählt nur Kopien direkt in diesem Ordner, alle Zeilen zusammen ergeben die Gesamtzahl. Ein Klick zeigt nur diesen Ordner.
3. **In der Mitte** steht jede Gruppe gleicher Dateien: ✔ BLEIBT oder ✖ KOPIE, mit Fundort. Klick eine Zeile an und wähle rechts „Diese soll bleiben“ oder „Auch behalten“, wenn du den Vorschlag ändern willst.
4. **Verschieben** oder **Papierkorb**, für eine Gruppe oder für alle angezeigten Kopien. Vorher siehst du die vollständige Liste und bestätigst sie.

Eine verschobene Kopie landet in `duplicates` in dem Ordner, in dem sie lag: `Urlaub\bild.jpg` wird zu `Urlaub\duplicates\bild.jpg`. „Verschieben rückgängig“ legt den letzten Vorgang zurück, auch nach einem Neustart.

Unter **Einstellungen** gibt es 10 Designs. „Kontrast“ nutzt Blau und Orange statt Grün und Rot.

## Was dich schützt

- Als Duplikat zählt nur gleicher Inhalt (Größe, dann SHA-256). Direkt vor jeder Aktion wird die Kopie noch einmal Byte für Byte mit der Datei verglichen, die bleibt.
- Von jeder Gruppe bleibt immer mindestens eine Datei.
- Verschieben und Zurücklegen überschreiben nie etwas.
- Gelöscht wird nur in den Papierkorb. Auf USB-Sticks und Netzlaufwerken gibt es keinen, dort geht nur Verschieben.

## Was ausgelassen wird

Ordner namens `duplicates`, Windows- und Programmordner, Ordner von Entwicklungsprojekten wie `.git` und `node_modules`, Systemdateien, leere Dateien, Verknüpfungen und Dateien, die nur in der Cloud liegen. Unter „Hinweise“ steht, was bei der Suche ausgelassen wurde.

## Aufbau

- `platzmacher/core.py`: Suche, Verschieben, Rückgängig
- `platzmacher/windows.py`: Papierkorb und Vorschaubilder
- `platzmacher/app.py`: Oberfläche
- `platzmacher/theme.py`: Designs
- `tests/`: `py -m unittest discover -s tests -t .`

Die erste Version (`find_duplicates.py`) liegt in der Git-Historie, zuletzt in Commit `09d1b3f`.
