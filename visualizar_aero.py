"""Replay AERO JPEGs and display only metrics backed by the selected evidence."""

import argparse
import csv
import json
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from PIL import Image, ImageTk


def load_session(path):
    lab = path / "metricas.json"
    metrics = json.loads(lab.read_text(encoding="utf-8")) if lab.is_file() else None
    analysis = path / "recepcao" if metrics else path
    report = json.loads((analysis / "resumo.json").read_text(encoding="utf-8"))
    with (analysis / "quadros.csv").open(newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    streams = {}
    for row in rows:
        key = f"{row['flow']}_h{row['header_bytes']}"
        streams.setdefault(key, []).append(row)
    return analysis, report["jpeg_candidates"], streams, metrics


class Viewer:
    def __init__(self, root, data):
        self.root = root
        self.analysis, self.summary, self.streams, self.lab = data
        self.index = 0
        self.timer = None
        self.playing = True
        self.photo = None
        root.title("AERO | Reproducao experimental")
        root.geometry("760x630")
        root.configure(bg="#102232")
        ttk.Style(root).theme_use("clam")

        title = "AERO  /  SIMULAÇÃO LOCAL" if self.lab else "AERO  /  CAPTURA REPRODUZIDA"
        tk.Label(root, text=title, bg="#102232", fg="#f1f6fb",
                 anchor="w", font=("Segoe UI", 17, "bold")).pack(fill="x", padx=22, pady=(16, 8))
        self.stream = ttk.Combobox(root, state="readonly", values=list(self.streams))
        self.stream.pack(fill="x", padx=22)
        self.stream.bind("<<ComboboxSelected>>", self.restart)
        self.canvas = tk.Label(root, bg="#080f17", fg="#e1eaf5", text="Sem quadros JPEG")
        self.canvas.pack(fill="both", expand=True, padx=22, pady=12)
        self.status = tk.Label(root, bg="#102232", fg="#e1eaf5", justify="left",
                               anchor="w", font=("Segoe UI", 10))
        self.status.pack(fill="x", padx=22)
        buttons = ttk.Frame(root)
        buttons.pack(anchor="w", padx=22, pady=(8, 14))
        self.pause = ttk.Button(buttons, text="Pausar", command=self.toggle)
        self.pause.pack(side="left")
        ttk.Button(buttons, text="Reiniciar", command=self.restart).pack(side="left", padx=8)
        if self.streams:
            self.stream.current(0)
            self.render()
        else:
            self.status.configure(text="FPS, perdas e latência indisponíveis nesta captura.")

    def restart(self, _event=None):
        self.index = 0
        self.playing = True
        self.pause.configure(text="Pausar")
        self.render()

    def toggle(self):
        rows = self.streams.get(self.stream.get())
        if not rows:
            return
        if self.index + 1 == len(rows):
            self.restart()
            return
        self.playing = not self.playing
        self.pause.configure(text="Pausar" if self.playing else "Continuar")
        self.render()

    def advance(self):
        self.timer = None
        self.index += 1
        self.render()

    def render(self):
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        key = self.stream.get()
        rows = self.streams.get(key)
        if not rows:
            return
        row = rows[self.index]
        stats = self.summary[key]
        with Image.open(self.analysis / key / row["jpeg"]) as image:
            image.thumbnail((680, 398))
            self.photo = ImageTk.PhotoImage(image)
        self.canvas.configure(image=self.photo, text="")
        fps = stats["received_fps"]
        rate = f"{fps:.2f}" if fps is not None else "indisponível"
        if self.lab:
            lab = self.lab
            losses = (f"{lab['missing_frames']}/{lab['frames_expected']} quadros · "
                      f"{lab['missing_fragments']}/{lab['fragments_expected']} fragmentos")
            latency = f"{lab['latency_ms_median']:.2f} ms (mediana, geração → último fragmento)"
        else:
            losses = "indisponíveis sem denominador ou sequência validada"
            latency = "indisponível sem relógio de origem"
        self.status.configure(text=(f"Quadro {self.index + 1}/{len(rows)}   ·   {row['width']} × {row['height']}"
                                    f"   ·   FPS recebido {rate}\n"
                                    f"Perdas: {losses}\nLatência estimada: {latency}"))
        if self.playing and self.index + 1 < len(rows):
            delta = float(rows[self.index + 1]["unix_seconds"]) - float(row["unix_seconds"])
            self.timer = self.root.after(max(1, round(1000 * delta)), self.advance)
        elif self.index + 1 == len(rows):
            self.playing = False
            self.pause.configure(text="Reproduzir")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=Path)
    parser.add_argument("--smoke-test", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = tk.Tk()
    viewer = Viewer(root, load_session(args.session))
    if args.smoke_test:
        root.update()
        if viewer.photo is None:
            raise RuntimeError("Nenhum JPEG foi exibido")
        print(viewer.status.cget("text"))
        root.destroy()
        return
    root.mainloop()


if __name__ == "__main__":
    main()
