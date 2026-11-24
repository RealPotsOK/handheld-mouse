"""Exercise gaming finger-grip handle V2 — CadQuery CAD master.

Requested V2 changes:
* EXACTLY four user buttons: three 11 x 11 mm printed finger paddles,
  plus one top-mounted thumb button (12 mm panel-mount nominal switch).
* Compartments/space envelopes: ESP-01S, PCF8574 carrier, protected 1S LiPo.
* Keep-out volumes for MANDATORY 3.3V regulator and OPTIONAL 1S charger.
* Two split clamshell halves + three printable finger paddles.

This is a mechanical *fit prototype*, not a dimensionally validated final product.
Before final build, measure actual boards, battery (including protection), switches,
charger/regulator, wires, and fasteners. Dimensions in mm.

Run: python generate_handle_v2.py
Requirements: cadquery, OCP, trimesh (mesh checking only).
"""
from pathlib import Path
import cadquery as cq
from cadquery import exporters

ROOT=Path(__file__).resolve().parent
STEP=ROOT/'step'; STL=ROOT/'stl'
STEP.mkdir(exist_ok=True); STL.mkdir(exist_ok=True)

# ------------------ EDITABLE DESIGN PARAMETERS ------------------
HEIGHT=132.0
WALL=2.6
# Ring, middle, index positions measured from base, respectively
FINGER_Z=(43.0,68.0,93.0)
FINGER_CAP=(11.0,11.0)          # visible paddle exact nominal size (X x Z)
FINGER_SLOT=(11.6,11.6)        # sliding window, printer tuning required
FINGER_FLANGE=(14.0,14.0)      # prevents falling out of shell
BUTTON_CENTER_X=0.0
THUMB_PANEL_HOLE_D=12.4         # for nominal 12 mm switch thread; CHECK vendor specs
THUMB_SWITCH_CENTER=(0.0,-1.0)
BATTERY_ENVELOPE=(24.0,7.0,45.0) # PLACEHOLDER for 1S battery incl tabs/wires
ESP01S_ENVELOPE=(15.0,8.0,25.0)
PCF8574_CARRIER_ENVELOPE=(18.0,4.0,20.0)
REGULATOR_ENVELOPE=(14.0,8.0,7.0)  # MANDATORY unless chosen charger has 3.3V regulated output
CHARGER_ENVELOPE=(25.0,4.0,13.0)   # OPTIONAL future 1S charger, not selected

# Outer sculpted ellipse: height, x radius, y radius, y center
STATIONS=[(0,16.0,15.4,0.0), (7,17.5,17.0,0.5),
          (29,18.4,17.8,0.2), (51,18.0,17.7,-0.8),
          (78,18.8,18.3,-1.0), (104,19.1,18.5,0.3),
          (121,19.1,18.0,1.3), (132,17.2,16.2,1.6)]


def interp(z):
    if z<=STATIONS[0][0]: return STATIONS[0][1:]
    for a,b in zip(STATIONS[:-1],STATIONS[1:]):
        if a[0]<=z<=b[0]:
            t=(z-a[0])/(b[0]-a[0])
            return tuple(a[i]+t*(b[i]-a[i]) for i in range(1,4))
    return STATIONS[-1][1:]


def loft(stations):
    ws=[cq.Workplane('XY').ellipse(rx,ry).val().translate(cq.Vector(0,dy,z))
        for z,rx,ry,dy in stations]
    return cq.Solid.makeLoft(ws,ruled=False)


def box_round_xz(x,y,z,r,at):
    # Fillet edges running along depth (Y), leaving the flat push-button face.
    return (cq.Workplane('XY').box(x,y,z)
            .edges('|Y').fillet(r).val().translate(cq.Vector(*at)))

outer=loft(STATIONS)
innerzs=[3,8,25,51,78,104,121,129]
inner=loft([(z,interp(z)[0]-WALL,interp(z)[1]-WALL,interp(z)[2]) for z in innerzs])
shell=outer.cut(inner)

# Three small square openings on the forward/front (negative Y) face.
for z in FINGER_Z:
    opening=box_round_xz(FINGER_SLOT[0],29.0,FINGER_SLOT[1],1.25,(BUTTON_CENTER_X,-23.0,z))
    shell=shell.cut(opening)

# Threaded thumb switch hole in the top roof. Panel switch is a purchasable
# component — visual placeholder is in the STEP assembly but NOT a printable cap.
thumbhole=cq.Solid.makeCylinder(THUMB_PANEL_HOLE_D/2,20.0,
    cq.Vector(THUMB_SWITCH_CENTER[0],THUMB_SWITCH_CENTER[1],116.0),cq.Vector(0,0,1))
shell=shell.cut(thumbhole)

# Service features for eventual battery operation (hardware yet to be chosen).
usbport=box_round_xz(10.2,7.0,6.0,1.0,(0,5.8,3.3))
shell=shell.cut(usbport)
switchport=cq.Workplane().box(9.0,14.0,4.4).val().translate(cq.Vector(0,19,27))
shell=shell.cut(switchport)
ledhole=cq.Solid.makeCylinder(1.55,12.0,cq.Vector(0,-25,115),cq.Vector(0,1,0))
shell=shell.cut(ledhole)

# Wrist-strap lug positioned at lower rear.
lug=box_round_xz(9,7,9,1.8,(0,19,8.5))
shell=shell.fuse(lug)
lughole=cq.Solid.makeCylinder(1.8,14,cq.Vector(-7,19,8.5),cq.Vector(1,0,0))
shell=shell.cut(lughole)

# Split at Y=0; retain y seam so previous styling and grip shape remain.
frontspace=cq.Workplane().box(120,100,180).val().translate(cq.Vector(0,-50,66))
backspace=cq.Workplane().box(120,100,180).val().translate(cq.Vector(0,50,66))
front=shell.intersect(frontspace)
back=shell.intersect(backspace)

# Four M2 nominal fastener locations, moved away from button paddles and the
# primary battery zone. Molded bosses / screw length need a physical fit test.
for x in (-11.0,11.0):
    for z in (27.0,121.0):
        fpost=cq.Solid.makeCylinder(3.0,10.6,cq.Vector(x,-10.6,z),cq.Vector(0,1,0))
        front=front.fuse(fpost)
        fpilot=cq.Solid.makeCylinder(0.96,12.0,cq.Vector(x,1,z),cq.Vector(0,-1,0))
        front=front.cut(fpilot)
        bpost=cq.Solid.makeCylinder(3.0,11.5,cq.Vector(x,0,z),cq.Vector(0,1,0))
        back=back.fuse(bpost)
        thru=cq.Solid.makeCylinder(1.20,21.5,cq.Vector(x,-1,z),cq.Vector(0,1,0))
        back=back.cut(thru)
        counterbore=cq.Solid.makeCylinder(2.4,9.5,cq.Vector(x,13,z),cq.Vector(0,1,0))
        back=back.cut(counterbore)

# The paddles install from *inside* the front shell before the enclosure is shut:
# the 11x11 mm face passes through an 11.6x11.6 window, while the larger
# 14x14 mm flange behind the window prevents outward escape.
paddles=[]
for index,z in enumerate(FINGER_Z,1):
    rx,ry,dy=interp(z)
    yfront=dy-ry
    face=box_round_xz(11.0,3.0,11.0,1.7,(0,yfront-0.1,z))
    shaft=box_round_xz(7.2,5.7,7.2,1.0,(0,yfront+3.45,z))
    flange=box_round_xz(14.0,1.4,14.0,1.9,(0,yfront+5.25,z))
    actuator=box_round_xz(4.3,3.3,4.3,0.65,(0,yfront+7.2,z))
    paddle=face.fuse(shaft).fuse(flange).fuse(actuator)
    paddles.append(paddle)

# Hardware volumes: dimensional reference only, NOT printable parts.
def keepout(size,center):
    return cq.Workplane().box(*size).val().translate(cq.Vector(*center))

battery=keepout(BATTERY_ENVELOPE,(0,4.8,67.0))  # mid grip
esp=keepout(ESP01S_ENVELOPE,(0,7.5,31.0))      # bottom electronics, RF keep-out must be checked
pcf=keepout(PCF8574_CARRIER_ENVELOPE,(0,9.0,107.0))
reg=keepout(REGULATOR_ENVELOPE,(0,-3.0,26.0))
charger=keepout(CHARGER_ENVELOPE,(0,1.0,11.0))
# a narrow finger-switch PCB and three tactile switch footprints are only schematic.
fingerpcb=keepout((13.5,1.6,74.0),(0,-8.0,68.0))
switches=[keepout((6.0,3.6,6.0),(0,-11.0,z)) for z in FINGER_Z]
# Placeholder panel-mounted momentary switch, not a printed part.
thumbthread=cq.Solid.makeCylinder(5.95,17.0,cq.Vector(0,-1.0,118.2),cq.Vector(0,0,1))
thumbcap=cq.Solid.makeCylinder(8.0,2.9,cq.Vector(0,-1.0,132.3),cq.Vector(0,0,1))
thumbhw=thumbthread.fuse(thumbcap)
# Optional status LED space envelope.
led=cq.Solid.makeCylinder(1.35,5,cq.Vector(0,-19.5,115),cq.Vector(0,1,0))

printable={'front_shell':front,'back_shell':back,
           'finger_paddle_1_ring':paddles[0],
           'finger_paddle_2_middle':paddles[1],
           'finger_paddle_3_index':paddles[2]}

# Export complete named CAD assembly to a STEP importable in FreeCAD.
assembly=cq.Assembly(name='Exercise_Grip_V2')
assembly.add(front,name='01_Front_shell_print',color=cq.Color(0.17,0.20,0.23))
assembly.add(back,name='02_Rear_shell_print',color=cq.Color(0.22,0.25,0.28))
for i,b in enumerate(paddles):
    assembly.add(b,name=f'0{i+3}_Finger_paddle_{i+1}_11mm_PRINT',color=cq.Color(0.98,0.41,0.10))
assembly.add(thumbhw,name='Thumb_12mm_switch_REFERENCE',color=cq.Color(0.98,0.45,0.11))
assembly.add(battery,name='Battery_1S_24x7x45_PLACEHOLDER',color=cq.Color(0.19,0.73,0.43))
assembly.add(esp,name='ESP01S_PLACEHOLDER',color=cq.Color(0.07,0.52,0.27))
assembly.add(pcf,name='PCF8574_CARRIER_PLACEHOLDER',color=cq.Color(0.11,0.56,0.40))
assembly.add(reg,name='3V3_Regulator_MANDATORY_PLACEHOLDER',color=cq.Color(0.19,0.48,0.85))
assembly.add(charger,name='1S_Charger_OPTIONAL_PLACEHOLDER',color=cq.Color(0.32,0.50,0.80))
assembly.add(fingerpcb,name='Switch_carrier_PLACEHOLDER',color=cq.Color(0.05,0.42,0.25))
for i,s in enumerate(switches):
    assembly.add(s,name=f'Finger_switch_{i+1}_PLACEHOLDER',color=cq.Color(0.86,0.85,0.72))
assembly.add(led,name='LED_OPTIONAL_PLACEHOLDER',color=cq.Color(0.25,0.72,1.0))
assembly_file=ROOT/'Exercise_Handle_Controller_V2_Assembly.step'
assembly.save(str(assembly_file),exportType='STEP')

# Printable STEP files keep assembly coordinates. Print STLs are reoriented,
# each translated to Z=0 and to the XY origin of its bed footprint.
for name,s in printable.items():
    exporters.export(s,str(STEP/f'{name}.step'))
    if name=='front_shell':
        st=s.rotate((0,0,0),(1,0,0),90)
    elif name=='back_shell':
        st=s.rotate((0,0,0),(1,0,0),-90)
    else:
        st=s.rotate((0,0,0),(1,0,0),-90)
    bb=st.BoundingBox()
    st=st.translate(cq.Vector(-(bb.xmin+bb.xmax)/2,-(bb.ymin+bb.ymax)/2,-bb.zmin))
    exporters.export(st,str(STL/f'{name}.stl'),tolerance=0.09,angularTolerance=0.17)

# Mesh sanity checking, without silently changing master CAD.
try:
    import trimesh
    for name in printable:
        m=trimesh.load(str(STL/f'{name}.stl'),force='mesh')
        print(f'MESH {name}: watertight={m.is_watertight}, faces={len(m.faces)}, components={len(m.split())}')
except Exception as e:
    print('Mesh checking unavailable:',e)

print('\nCAD PARTS:')
for name,s in printable.items():
    bb=s.BoundingBox()
    print(f'{name:29s} V={s.Volume():10.1f} mm³; bounding box {bb.xlen:5.1f} x {bb.ylen:5.1f} x {bb.zlen:6.1f}; solids={len(s.Solids())}; valid={s.isValid()}')

# Fit checks: user must verify against real physical components.
# Complex B-rep boolean collision detection is intentionally not performed here;
# run the FreeCAD visual fit inspection before committing to a PCB or battery.
print('Assembly exported:',assembly_file)
