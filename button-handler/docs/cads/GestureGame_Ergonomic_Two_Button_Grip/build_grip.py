"""Build the two-button grip with the FreeCAD Python runtime. All dimensions are in mm."""

from pathlib import Path

import FreeCAD as App
import MeshPart
import Part

OUTPUT = Path(__file__).resolve().parent
V = App.Vector
Y = V(0, 1, 0)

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
# The shortened inner loft leaves solid caps at the base and crown.
INNER_STATIONS = ((3.1, 34.9, -34.9, 34.9), *PROFILE[3:-3])
WALL_INSET = 2.8
BUTTONS = (("Index", 98, -18.1), ("Middle", 74, -18.1))
SWITCH_BORE = 12.3
SWITCH_BEZEL = 17.3
NUT_CLEARANCE = 19.2
SEAT_THICKNESS = 3.1


def loft(rows, inset=0):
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
                V(x * (width - inset), (rear + front) / 2 + y * ((rear - front) / 2 - inset), z)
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


def box(x, y, z, dx, dy, dz):
    return Part.makeBox(dx, dy, dz, V(x, y, z))


def bore(x, y, z, diameter, length):
    return Part.makeCylinder(diameter / 2, length, V(x, y, z), Y)


def validate(label, shape):
    if not shape.isValid() or len(shape.Solids) != 1:
        raise ValueError(f"{label} must be a single valid solid")


def add_feature(doc, group, name, label, shape, color):
    feature = doc.addObject("Part::Feature", name)
    feature.Label = label
    feature.Shape = shape
    group.addObject(feature)
    if App.GuiUp:
        feature.ViewObject.ShapeColor = color
        feature.ViewObject.DisplayMode = "Shaded"
    return feature


def build():
    outer = loft(PROFILE)
    inner = loft(INNER_STATIONS, WALL_INSET)
    validate("Exterior", outer)
    validate("Cavity", inner)
    spill = inner.cut(outer)
    if spill.Volume > 0.01:
        raise ValueError(f"Cavity breaks through the exterior loft by {spill.Volume:.3f} mm³ ({spill.BoundBox})")

    front_region = box(-50, -55, -1, 100, 55, 145)
    rear_region = box(-50, 0, -1, 100, 45, 145)
    front_envelope = outer.common(front_region)
    rear_envelope = outer.common(rear_region)
    hollow = outer.cut(inner)
    front = hollow.common(front_region)
    rear = hollow.common(rear_region)

    switches = []
    for name, z, seat in BUTTONS:
        land = bore(0, -28, z, 23.6, 22).common(front_envelope)
        front = front.fuse(land)
        front = front.cut(bore(0, -50, z, 18.8, seat + 50))
        front = front.cut(bore(0, seat - 1, z, SWITCH_BORE, 22))
        front = front.cut(bore(0, seat + SEAT_THICKNESS, z, NUT_CLEARANCE, -2 - seat - SEAT_THICKNESS))

        seating_ring = bore(0, seat + 0.1, z, SWITCH_BEZEL, 2.8).cut(
            bore(0, seat, z, SWITCH_BORE + 0.15, 3.1)
        )
        if seating_ring.cut(front).Volume > 0.05:
            raise ValueError(f"{name} switch lacks a full seating surface")
        # The nominal 21 mm switch includes its visible head and internal terminals.
        cap = bore(0, seat - 3.7, z, SWITCH_BEZEL, 3.7)
        barrel = bore(0, seat, z, 12, 17.3)
        nut = bore(0, seat + SEAT_THICKNESS, z, 18, 2.5).cut(bore(0, seat, z, 12.4, 6))
        switches.append((name, cap.fuse(barrel), nut))

    # Four M3 screws go through the palm half. Their heads seat 4 mm above the seam.
    for z in (19, 118):
        for x in (-9, 9):
            front = front.fuse(bore(x, -48, z, 8.4, 48).common(front_envelope))
            rear = rear.fuse(bore(x, 0, z, 8.4, 37).common(rear_envelope))
            front = front.cut(bore(x, -10, z, 2.5, 11))
            rear = rear.cut(bore(x, -1, z, 3.4, 7))
            rear = rear.cut(bore(x, 4, z, 6.6, 40))

    # Rear shelves accept adhesive pads. The XIAO sits flat with its USB-C facing +Y.
    usb_height = 40.9
    rear = rear.fuse(box(-10.3, 0, 35, 20.6, 29, 3.1).common(rear_envelope))
    rear = rear.cut(box(-9.2, 14, 38.4, 18.4, 4.1, 2.0))
    rear = rear.cut(box(-7.8, 14.5, usb_height - 4.6, 15.6, 21, 9.2))
    # A vertical adhesive landing places the IMU well clear of the finger terminals.
    rear = rear.fuse(box(-9.5, 14.7, 51, 19, 14, 23.5).common(rear_envelope))
    board = box(-8.9, -3.3, 38.6, 17.8, 21.1, 1.6)
    receptacle = box(-4.5, 11.4, 40.2, 9, 7.4, 3.2)
    imu = box(-8.2, 10.9, 52.2, 16.4, 3.3, 21.2)
    cable = box(-7.5, 18.8, usb_height - 4.25, 15, 22, 8.5)

    front = front.removeSplitter()
    rear = rear.removeSplitter()
    validate("Finger shell", front)
    validate("Palm shell", rear)
    if front.common(rear).Volume > 0.01:
        raise ValueError("Shells interfere at the seam")

    references = [(name, shape) for name, switch, nut in switches for shape in (switch, nut)]
    references += [("XIAO board", board), ("USB-C receptacle", receptacle), ("GY-521", imu), ("USB-C plug", cable)]
    for name, shape in references:
        overlap = front.common(shape).Volume + rear.common(shape).Volume
        if overlap > 0.05:
            raise ValueError(f"Shell interferes with {name} by {overlap:.3f} mm³")

    for z in (30, 70, 100):
        plane = Part.Plane(V(0, 0, z), V(0, 0, 1)).toShape(-45, 45, -50, 45)
        bounds = outer.section(plane).BoundBox
        print(f"Depth at {z} mm: {bounds.YLength:.2f} mm")
    crown = outer.common(box(-45, -55, 110, 90, 100, 31)).BoundBox
    print(f"Thumb crown depth: {crown.YLength:.2f} mm")
    print(f"Span (W × D × H): {outer.BoundBox.XLength:.2f} × "
          f"{outer.BoundBox.YLength:.2f} × {outer.BoundBox.ZLength:.2f} mm")

    doc = App.newDocument("ErgonomicTwoButtonGrip")
    doc.Label = "GestureGame Ergonomic Two-Button Grip"
    shells = doc.addObject("App::DocumentObjectGroup", "Shells")
    guides = doc.addObject("App::DocumentObjectGroup", "References")
    guides.Label = "Hardware references"
    add_feature(doc, shells, "FingerShell", "Finger shell", front, (0.66, 0.69, 0.74))
    add_feature(doc, shells, "PalmShell", "Palm shell", rear, (0.64, 0.67, 0.72))
    for name, switch, nut in switches:
        add_feature(doc, guides, name + "Switch", name + " switch · Ø17.3 mm bezel", switch, (0.21, 0.24, 0.29))
        nut_feature = add_feature(doc, guides, name + "Nut", name + " retaining nut", nut, (0.7, 0.73, 0.76))
        if App.GuiUp:
            nut_feature.Visibility = False
    for name, label, shape, color in (
        ("XIAO", "XIAO ESP32S3 Plus · nominal PCB", board.fuse(receptacle), (0.19, 0.47, 0.36)),
        ("IMU", "GY-521 · nominal board", imu, (0.17, 0.35, 0.6)),
        ("CableGauge", "USB-C plug clearance · 15 × 8.5 mm", cable, (0.3, 0.32, 0.35)),
    ):
        model = add_feature(doc, guides, name, label, shape, color)
        if App.GuiUp:
            model.Visibility = False

    doc.recompute()
    if App.GuiUp:
        import FreeCADGui as Gui

        Gui.activeDocument().activeView().viewAxonometric()
        Gui.activeDocument().activeView().fitAll()
    doc.saveAs(str(OUTPUT / "GestureGame_Ergonomic_Two_Button_Grip.FCStd"))
    Part.export([doc.FingerShell, doc.PalmShell], str(OUTPUT / "Grip_Shells.step"))

    for name, shape, angle in (("Finger_Shell", front, -90), ("Palm_Shell", rear, 90)):
        # Place the seam on the build plate for the print files.
        print_shape = shape.copy()
        print_shape.rotate(V(), V(1, 0, 0), angle)
        mesh = MeshPart.meshFromShape(
            Shape=print_shape, LinearDeflection=0.055, AngularDeflection=0.10, Relative=False,
        )
        if not mesh.isSolid() or mesh.countComponents() != 1:
            raise ValueError(f"{name} STL must be a single closed mesh")
        mesh.translate(0, 0, -mesh.BoundBox.ZMin)
        mesh.write(str(OUTPUT / (name + ".stl")))
        print(f"{name}: valid solid and closed STL ({mesh.CountFacets} triangles)")
    return doc


if __name__ == "__main__":
    build()
