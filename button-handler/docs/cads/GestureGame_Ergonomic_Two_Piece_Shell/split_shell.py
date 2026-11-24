"""Split the closed 2 mm grip shell into its front and rear CAD parts."""

from pathlib import Path
from runpy import run_path

import FreeCAD as App
import Part

OUTPUT = Path(__file__).resolve().parent
SOURCE = OUTPUT.parent / "GestureGame_Ergonomic_Closed_Shell" / "build_shell.py"
WALL = 2.0


def cavity_profile(profile):
    heights = [row[0] for row in profile]
    floor = heights[0] + WALL
    ceiling = heights[-1] - WALL
    curves = []
    for column in (1, 2, 3):
        curve = Part.BSplineCurve()
        curve.interpolate(Points=[App.Vector(row[column], 0, row[0]) for row in profile], Parameters=heights)
        curves.append(curve)
    first = (floor, *(curve.value(floor).x for curve in curves))
    last = (ceiling, *(curve.value(ceiling).x for curve in curves))
    rows = [first, *(row for row in profile if floor < row[0] < ceiling), last]
    return [(z, half_width - WALL, finger + WALL, palm - WALL) for z, half_width, finger, palm in rows]


def build():
    source = run_path(str(SOURCE))
    profile = source["PROFILE"]
    loft = source["loft"]
    exterior = loft(profile)
    # A section inset keeps the flat split stable on the rounded crown.
    cavity = loft(cavity_profile(profile))
    if cavity.cut(exterior).Volume > 0.001:
        raise ValueError("The cavity must be enclosed by the exterior")
    shell = exterior.cut(cavity)
    bounds = shell.BoundBox
    x = bounds.XMin - 1
    z = bounds.ZMin - 1
    width = bounds.XLength + 2
    height = bounds.ZLength + 2

    # Negative Y faces the fingers. The mating faces lie on Y=0.
    front_region = Part.makeBox(width, 1 - bounds.YMin, height, App.Vector(x, bounds.YMin - 1, z))
    rear_region = Part.makeBox(width, bounds.YMax + 1, height, App.Vector(x, 0, z))
    front = shell.common(front_region).removeSplitter()
    rear = shell.common(rear_region).removeSplitter()

    for shape in (front, rear):
        if not shape.isValid() or len(shape.Solids) != 1 or not shape.Shells[0].isClosed():
            raise ValueError("Each half must be a single valid solid")
    if front.common(rear).Volume > 0.01 or abs(front.Volume + rear.Volume - shell.Volume) > shell.Volume * 0.001:
        raise ValueError("The halves must reproduce the original wall and meet at the seam")

    doc = App.newDocument("ErgonomicTwoPieceShell")
    doc.Label = "GestureGame Ergonomic Two-Piece Shell"
    front_model = doc.addObject("Part::Feature", "FrontShell")
    front_model.Label = "Front shell · finger side"
    front_model.Shape = front
    rear_model = doc.addObject("Part::Feature", "RearShell")
    rear_model.Label = "Rear shell · palm side"
    rear_model.Shape = rear
    for model, color in ((front_model, (0.66, 0.69, 0.74)), (rear_model, (0.59, 0.63, 0.69))):
        if App.GuiUp:
            model.ViewObject.ShapeColor = color
            model.ViewObject.DisplayMode = "Shaded"
    doc.recompute()
    if App.GuiUp:
        import FreeCADGui as Gui

        Gui.activeDocument().activeView().viewAxonometric()
        Gui.activeDocument().activeView().fitAll()
    doc.saveAs(str(OUTPUT / "GestureGame_Ergonomic_Two_Piece_Shell.FCStd"))
    Part.export([front_model, rear_model], str(OUTPUT / "Grip_Shell_Assembly.step"))
    Part.export([front_model], str(OUTPUT / "Front_Shell.step"))
    Part.export([rear_model], str(OUTPUT / "Rear_Shell.step"))
    return doc


if __name__ == "__main__":
    build()
