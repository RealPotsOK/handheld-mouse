"""Build the closed grip shell in FreeCAD. All dimensions are in mm."""

from pathlib import Path

import FreeCAD as App
import Part

OUTPUT = Path(__file__).resolve().parent
V = App.Vector
WALL = 2.0

# Height, half-width, finger side Y, palm side Y. The hand wraps around -Y.
PROFILE = (
    (0, 30, -30, 30), (0.8, 33, -33, 33), (2.4, 34.7, -34.7, 34.7),
    (4.2, 35, -35, 35), (6.1, 34.7, -34.7, 34.7), (8, 33.5, -33.5, 33.5),
    (13, 30.5, -29.5, 30.5), (20, 25.1, -24, 25.7), (30, 21.3, -19.8, 22.2),
    (42, 19.2, -17.9, 21.4), (54, 18.4, -17.7, 21.8), (64, 18.6, -20, 22.7),
    (70, 19.1, -22.4, 22.6), (77, 19.6, -22.4, 22.1),
    (88, 20.6, -21.6, 21.5), (100, 22.5, -22.3, 21.7), (108, 24.6, -25.1, 22.4),
    (114, 26.5, -30.6, 22.5), (120, 28.1, -40.4, 21.7),
    (124, 28.3, -43.8, 20.3), (128, 26.4, -41.2, 18.1),
    (132, 23, -34.3, 14.4), (136, 17.2, -25.4, 8.4),
    (138.7, 10, -17, 1.2), (139.7, 5, -12.6, -3), (140, 1.6, -9.6, -6.4),
)


def loft(rows):
    # Interpolate the four Bézier poles of each quadrant in height. Using Z as
    # the shared spline parameter keeps each horizontal section planar.
    k = 0.5522847498
    quarter = ((1, 0), (1, k), (k, 1), (0, 1))
    heights = [row[0] for row in rows]
    surfaces = []
    for turn in range(4):
        columns = []
        for u, v in quarter:
            x, y = ((u, v), (-v, u), (-u, -v), (v, -u))[turn]
            curve = Part.BSplineCurve()
            curve.interpolate(Points=[
                V(x * width, (rear + front) / 2 + y * (rear - front) / 2, z)
                for z, width, front, rear in rows
            ], Parameters=heights)
            columns.append(curve)
        surface = Part.BSplineSurface()
        surface.buildFromPolesMultsKnots(
            [column.getPoles() for column in columns], [4, 4], columns[0].getMultiplicities(),
            [0., 1.], columns[0].getKnots(), False, False, 3, columns[0].Degree,
        )
        surfaces.append(surface)
    sides = [surface.toShape() for surface in surfaces]
    caps = [Part.Face(Part.Wire([s.vIso(z).toShape() for s in surfaces])) for z in (heights[0], heights[-1])]
    shell = Part.makeShell(sides + caps)
    solid = Part.makeSolid(shell)
    if solid.Volume < 0:
        solid.reverse()
    return solid


def build():
    exterior = loft(PROFILE)
    cavity = exterior.makeOffsetShape(-WALL, 0.01)
    if not exterior.isValid() or not cavity.isValid() or cavity.cut(exterior).Volume > 0.001:
        raise ValueError("The cavity must fit entirely inside the exterior")

    shell = exterior.cut(cavity)
    boundaries = shell.Shells
    if not shell.isValid() or len(shell.Solids) != 1 or len(boundaries) != 2:
        raise ValueError("Expected one hollow solid with two closed boundary shells")
    if not all(boundary.isClosed() for boundary in boundaries):
        raise ValueError("The wall has an opening")
    if abs(shell.Volume - (exterior.Volume - cavity.Volume)) > 0.05:
        raise ValueError("Shell volume does not match the exterior minus the cavity")

    document = App.newDocument("ErgonomicClosedShell")
    document.Label = "GestureGame Ergonomic Closed Shell"
    model = document.addObject("Part::Feature", "GripShell")
    model.Label = "Closed grip shell · nominal 2 mm wall"
    model.Shape = shell
    if App.GuiUp:
        import FreeCADGui as Gui

        model.ViewObject.ShapeColor = (0.66, 0.69, 0.74)
        model.ViewObject.DisplayMode = "Shaded"
        Gui.activeDocument().activeView().viewAxonometric()
        Gui.activeDocument().activeView().fitAll()

    document.recompute()
    document.saveAs(str(OUTPUT / "GestureGame_Ergonomic_Closed_Shell.FCStd"))
    Part.export([model], str(OUTPUT / "Grip_Shell.step"))
    print(f"Verified a closed hollow solid, 140 mm tall, with a {WALL:.1f} mm nominal wall.")
    return document


if __name__ == "__main__":
    build()
