"""Exercise Gaming Handle Controller V1, parametric CadQuery model.
Run: python generate_handle.py
Units: millimetres. Intended for fit/proof-of-concept, NOT manufacturing sign-off.
CadQuery 2.8+; STEP exports can be opened in FreeCAD.
"""
import math
from pathlib import Path
import cadquery as cq
from cadquery import exporters

ROOT=Path(__file__).resolve().parent
(RootStep:=ROOT/'step').mkdir(exist_ok=True)
(RootStl:=ROOT/'stl').mkdir(exist_ok=True)

# ================== USER PARAMETERS ==================
TOTAL_HEIGHT = 132.0
WALL = 2.6
BUTTON_Z = [24.0,49.0,74.0,99.0]    # button centers, pinky to index
FINGER_BUTTON_W = 14.6
FINGER_BUTTON_H = 13.2
FINGER_SLOT_W = 15.4                # ~0.4 mm per side, inspect printer fit
FINGER_SLOT_H = 14.0
THUMB_HOLE_DIAMETER = 17.2
SHELL_JOIN_Y = 0.0                   # front/back half-shell seam
# cross-section: height z, x radius, y radius, y center shift
STATIONS = [(0,16.0,15.4,0.0),(7,17.5,17.0,0.5),(29,18.4,17.8,0.2),
            (51,18.0,17.7,-0.8),(78,18.8,18.3,-1.0),(104,19.1,18.5,0.3),
            (121,19.1,18.0,1.3),(132,17.2,16.2,1.6)]
# ================== GEOMETRY ==================

def interpolate(z):
    if z<=STATIONS[0][0]: return STATIONS[0][1:]
    for a,b in zip(STATIONS[:-1],STATIONS[1:]):
        if a[0]<=z<=b[0]:
            t=(z-a[0])/(b[0]-a[0]);return tuple(a[i]+t*(b[i]-a[i]) for i in range(1,4))
    return STATIONS[-1][1:]

def elliptical_loft(sections):
    wires=[]
    for z,rx,ry,dy in sections:
        wires.append(cq.Workplane('XY').ellipse(rx,ry).val().translate(cq.Vector(0,dy,z)))
    return cq.Solid.makeLoft(wires, ruled=False)

outer=elliptical_loft(STATIONS)
inner_zs=[3,8,25,51,78,104,121,128]
inner=elliptical_loft([(z,interpolate(z)[0]-WALL,interpolate(z)[1]-WALL,interpolate(z)[2]) for z in inner_zs])
shell=outer.cut(inner)

# Finger holes, with rounded rectangular profiles.
for z in BUTTON_Z:
    cutter=(cq.Workplane('XY').box(FINGER_SLOT_W,26,FINGER_SLOT_H)
            .edges('|Y').fillet(2.1).val().translate(cq.Vector(0,-23,z)))
    shell=shell.cut(cutter)

# Top thumb button cutout (central axis near front / ergonomic thumb position)
thumb_cut=cq.Solid.makeCylinder(THUMB_HOLE_DIAMETER/2,20,cq.Vector(0,-1.0,120),cq.Vector(0,0,1))
shell=shell.cut(thumb_cut)

# USB C access cutout in lower end, and power switch in back near bottom.
usb_slot=cq.Workplane('XY').box(10.5,5.5,9.0).edges('|Z').fillet(1.1).val().translate(cq.Vector(0,5.8,2.0))
shell=shell.cut(usb_slot)
switch_slot=cq.Workplane('XY').box(10.0,14.0,4.5).val().translate(cq.Vector(0,19,21))
shell=shell.cut(switch_slot)
# Indicator window, near top front side (small LED pipe)
indicator_hole=cq.Solid.makeCylinder(1.6,11,cq.Vector(11,-26,120),cq.Vector(0,1,0))
shell=shell.cut(indicator_hole)

# Integral wrist-strap lug on rear near base, hole along X for a soft wrist loop.
strap_lug = (cq.Workplane('XY').box(9.0,6.0,9.0).edges('|Y').fillet(2.0)
             .val().translate(cq.Vector(0,19.0,8.5)))
shell=shell.fuse(strap_lug)
strap_hole = cq.Solid.makeCylinder(1.75,14,cq.Vector(-7,19.2,8.5),cq.Vector(1,0,0))
shell=shell.cut(strap_hole)

# Split into 2 printable clamshells. Seam is Y=0, each half is rear/front.
front_halfspace=cq.Workplane().box(120,100,180).val().translate(cq.Vector(0,-50,66))
back_halfspace=cq.Workplane().box(120,100,180).val().translate(cq.Vector(0,50,66))
front=shell.intersect(front_halfspace)
back=shell.intersect(back_halfspace)

# Four screw posts around the perimeter, M2 pilot vs M2 clearance holes.
# Back posts are drilled through; front posts receive pilot holes. 
# 10-18mm lengths may be required depending on screws and printed boss geometry.
for x in (-10.0,10.0):
    for z in (12.5,116.0):
        fpost=cq.Solid.makeCylinder(3.0,10.5,cq.Vector(x,-10.5,z),cq.Vector(0,1,0))
        front=front.fuse(fpost)
        fpilot=cq.Solid.makeCylinder(0.98,12.0,cq.Vector(x,1,z),cq.Vector(0,-1,0))
        front=front.cut(fpilot)
        bpost=cq.Solid.makeCylinder(3.0,11.5,cq.Vector(x,0,z),cq.Vector(0,1,0))
        back=back.fuse(bpost)
        bthru=cq.Solid.makeCylinder(1.20,22,cq.Vector(x,-1,z),cq.Vector(0,1,0))
        back=back.cut(bthru)
        cbore=cq.Solid.makeCylinder(2.45,10,cq.Vector(x,13,z),cq.Vector(0,1,0))
        back=back.cut(cbore)

# Finger button plungers. Individual parts, sliding through the face.
buttons=[]
for idx,z in enumerate(BUTTON_Z):
    rx,ry,dy=interpolate(z)
    yface=dy-ry
    # button outer plate just above shell outer skin
    face=(cq.Workplane('XY').box(FINGER_BUTTON_W,3.0,FINGER_BUTTON_H)
          .edges('|Y').fillet(2.0).val().translate(cq.Vector(0,yface-0.55,z)))
    # stalk behind the plate; stops short of rear cavity for switch travel adjustment
    stem=(cq.Workplane('XY').box(7.0,6.0,7.0)
          .edges('|Y').fillet(1.1).val().translate(cq.Vector(0,yface+3.5,z)))
    # Retainer lip larger than the slot, must be inserted from the inside before assembly
    flange=(cq.Workplane('XY').box(17.2,1.3,15.6)
            .edges('|Y').fillet(2.3).val().translate(cq.Vector(0,yface+6.0,z)))
    b=face.fuse(stem).fuse(flange)
    buttons.append(b)

# Thumb cap with shoulder, inserted from interior before rear case is closed.
thumb_face=cq.Solid.makeCylinder(10.0,3.3,cq.Vector(0,-1,132.0),cq.Vector(0,0,1))
thumb_stem=cq.Solid.makeCylinder(7.8,8.1,cq.Vector(0,-1,125.0),cq.Vector(0,0,1))
thumb_flange=cq.Solid.makeCylinder(9.9,1.4,cq.Vector(0,-1,125.0),cq.Vector(0,0,1))
thumb=thumb_face.fuse(thumb_stem).fuse(thumb_flange)

# Internal dummy solids for spatial planning; not printable electronics.
# Battery nominal envelope 28 x 7 x 45, confirm vendor dimensions before sourcing.
battery=cq.Workplane().box(28,7,45).edges('|Z').fillet(1.0).val().translate(cq.Vector(0,3.0,56))
# ESP-01S approximate board envelope 14.3 x 8 x 24.8 (PCB+component height)
esp01=cq.Workplane().box(14.3,7.0,24.8).val().translate(cq.Vector(0,7,110.5))
# Expander carrier can be custom PCB, dimensions are allowance only.
expander=cq.Workplane().box(18,3,19).val().translate(cq.Vector(0,6.2,88))
chargepcb=cq.Workplane().box(18,13,2).val().translate(cq.Vector(0,5,20))
chargeport=cq.Workplane().box(9.5,5.0,4.0).val().translate(cq.Vector(0,5.8,4.0))
# Panel-mount port can be wired to the charger PCB (not directly fixed to PCB).
regulator=cq.Workplane().box(19,10,2.5).val().translate(cq.Vector(0,5,28))
# Vertical custom finger switch board just behind front buttons (fit allowance).
buttonpcb=cq.Workplane().box(13,1.6,88).val().translate(cq.Vector(0,-10.0,61))
# switch sample blocks, no fastening holes or PCB pads yet
switches=[]
for z in BUTTON_Z:
    switches.append(cq.Workplane().box(6,3.5,6).val().translate(cq.Vector(0,-12.0,z)))
thumb_switch=cq.Workplane().box(7,7,4.0).val().translate(cq.Vector(0,-1,123))

# STEP assembly keeps parts distinct in FreeCAD.
assembly=cq.Assembly(name='Exercise_Handle_Controller_V1')
assembly.add(front,name='Front_shell',color=cq.Color(0.19,0.22,0.25))
assembly.add(back,name='Back_shell',color=cq.Color(0.25,0.29,0.32))
for i,b in enumerate(buttons):
    assembly.add(b,name=f'Finger_button_{i+1}',color=cq.Color(0.95,0.39,0.12))
assembly.add(thumb,name='Thumb_button',color=cq.Color(1.0,0.45,0.1))
assembly.add(battery,name='Battery_envelope',color=cq.Color(0.12,0.69,0.38))
assembly.add(esp01,name='ESP01S_envelope',color=cq.Color(0.18,0.55,0.22))
assembly.add(expander,name='PCF8574_PCB_envelope',color=cq.Color(0.15,0.49,0.25))
assembly.add(chargepcb,name='USB_C_charge_PCB_envelope',color=cq.Color(0.12,0.36,0.72))
assembly.add(chargeport,name='USB_C_panel_port_envelope',color=cq.Color(0.62,0.66,0.68))
assembly.add(regulator,name='BuckBoost_regulator_envelope',color=cq.Color(0.15,0.36,0.8))
assembly.add(buttonpcb,name='Finger_switch_PCB_envelope',color=cq.Color(0.13,0.50,0.29))
for i,s in enumerate(switches):
    assembly.add(s,name=f'Momentary_switch_{i+1}',color=cq.Color(0.88,0.88,0.82))
assembly.add(thumb_switch,name='Thumb_momentary_switch',color=cq.Color(0.88,0.88,0.82))
assembly.save(str(ROOT/'Exercise_Handle_Controller_V1_Assembly.step'),exportType='STEP')

parts={'front_shell':front,'back_shell':back,'thumb_button':thumb}
for i,b in enumerate(buttons): parts[f'finger_button_{i+1}']=b
for name,shape in parts.items():
    exporters.export(shape,str(RootStep/f'{name}.step'))
    # Arrange each individual item onto a horizontal build plate, with seam down
    # for the shell halves. STEP coordinates are not transformed.
    if name=='front_shell':
        pshape=shape.rotate((0,0,0),(1,0,0),90)
    elif name=='back_shell':
        pshape=shape.rotate((0,0,0),(1,0,0),-90)
    elif name.startswith('finger_button'):
        pshape=shape.rotate((0,0,0),(1,0,0),-90)
    else:
        pshape=shape.rotate((0,0,0),(1,0,0),180)
    bp=pshape.BoundingBox()
    pshape=pshape.translate(cq.Vector(-(bp.xmin+bp.xmax)/2,-(bp.ymin+bp.ymax)/2,-bp.zmin))
    exporters.export(pshape,str(RootStl/f'{name}.stl'),tolerance=0.13,angularTolerance=0.22)

# Repair rare tessellation edge gaps in STLs (STEP solids are the CAD master).
# This is a mesh-only repair; the source STEP remains exact B-rep geometry.
try:
    import trimesh
    for stl_path in RootStl.glob('*.stl'):
        tri = trimesh.load(stl_path, force='mesh')
        if not tri.is_watertight:
            tri.fill_holes()
            if not tri.is_watertight:
                print('WARNING: mesh needs additional repair:', stl_path.name)
            else:
                tri.export(stl_path)
except ImportError:
    print('NOTE: install trimesh to perform automatic STL manifold checks')

# Print check dimensions and watertight stats
for name,shape in parts.items():
    bb=shape.BoundingBox()
    print(f'{name:18s}  V={shape.Volume():9.0f} mm^3; BB=({bb.xlen:.1f},{bb.ylen:.1f},{bb.zlen:.1f}); solids={len(shape.Solids())}')
print('Assembly STEP: ',ROOT/'Exercise_Handle_Controller_V1_Assembly.step')
