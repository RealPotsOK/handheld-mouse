"""V5 ergonomic gaming handle: a SINGLE continuous, integrated three-button mounting spine.

The shell geometry is CadQuery editable source. STEP imports as separate solids in FreeCAD.
Three round, threaded finger buttons + one top button. Dimensions in mm.
Actual switch nut, terminals, LiPo, and circuit board must be measured before final print.
"""
from pathlib import Path
import cadquery as cq
from cadquery import exporters

ROOT=Path(__file__).resolve().parent
(ROOT/'step').mkdir(exist_ok=True);(ROOT/'stl').mkdir(exist_ok=True)

CASE_HEIGHT=139.0
WALL=2.8
FINGER_Z=(51.0,75.0,99.0) # index highest at z99; 24 mm pitch
HOLE_DIAM=12.3  # nominal Ø12 threaded panel button
BUTTON_HEAD_DIAM=17.3
SWITCH_TOTAL_LENGTH=21.0
SIDE_FACE_Y=-21.7  # face of continuous rail, facing fingers
SPINE_INNER_Y=-18.15 # 3.55mm face thickness
# A single racetrack-shaped (slot) pad spans ALL 3 buttons, no individual ring joints.
SPINE_CENTER_Z=75.0
SPINE_FRONT_LENGTH=78.0 # ends z=36..114
SPINE_FRONT_WIDTH=29.2  # Ø29.2 across X, no split-ring gap
SPINE_INTERNAL_LENGTH=71.0
SPINE_INTERNAL_WIDTH=22.4 # ≥2mm radial clearance for assumed Ø18 nut
# Outer rail flares smoothly to blend into existing elliptical handle surface.
SPINE_STATIONS=[
  (-21.7,78.0,29.2),
  (-19.5,79.2,30.1),
  (-15.2,81.8,34.0),
  (-7.0,86.0,39.0),
]
CASE_SCREW_X=11.7
CASE_SCREW_Z=(24.0,119.0) # away from button centers and inside nut area
THUMB_XY=(0.0,-2.8)
KEEP_OUTS={
 'LiPo_1S_22x7x40_PLACEHOLDER':((22,7,40),(0,6,80)),
 'ESP01S_24x7x20_PLACEHOLDER':((24,7,20),(0,5.3,42)),
 'PCF8574_22x8x12_PLACEHOLDER':((22,8,12),(0,5.3,119)),
 '3V3_REGULATOR_13x7x8_REQUIRED':((13,7,8),(0,-1.5,15)),
}
STATIONS=[
 (0.0,16.0,15.8,0.0),(8.0,17.1,17.0,0.0),(26.0,17.8,18.3,0.0),
 (39.0,18.1,18.5,0.25),(51.0,18.5,17.8,0.55),(63.0,19.1,18.6,-0.1),
 (76.0,19.2,17.7,0.5),(89.0,19.9,18.8,0.3),(101.0,20.1,18.1,0.75),
 (114.0,20.0,18.8,0.65),(126.0,19.4,18.2,1.15),(139.0,17.9,16.8,1.1),
]

def interp(z):
 if z<=STATIONS[0][0]:return STATIONS[0][1:]
 for a,b in zip(STATIONS,STATIONS[1:]):
  if a[0]<=z<=b[0]:
   f=(z-a[0])/(b[0]-a[0]);return tuple(a[k]+(b[k]-a[k])*f for k in range(1,4))
 return STATIONS[-1][1:]

def elliptical_loft(stations):
 wires=[cq.Workplane('XY').ellipse(rx,ry).val().translate(cq.Vector(0,cy,z)) for z,rx,ry,cy in stations]
 return cq.Solid.makeLoft(wires,ruled=False)

def slot_wire(y,length,width):
 return cq.Workplane('XZ',origin=(0,y,0)).center(0,SPINE_CENTER_Z).slot2D(length,width,angle=90).val()

def block(sz,pos):return cq.Workplane('XY').box(*sz).val().translate(cq.Vector(*pos))
def roundedbox(w,d,h,r,pos):return cq.Workplane('XY').box(w,d,h).edges('|Y').fillet(r).val().translate(cq.Vector(*pos))
def cyl_y(radius,length,y,z):return cq.Solid.makeCylinder(radius,length,cq.Vector(0,y,z),cq.Vector(0,1,0))

outer=elliptical_loft(STATIONS)
inner_z=[WALL,10,25,39,51,63,76,89,101,114,126,CASE_HEIGHT-WALL]
inner=elliptical_loft([(z,interp(z)[0]-WALL,interp(z)[1]-WALL,interp(z)[2]) for z in inner_z])
shell=outer.cut(inner)

# NEW V5: a single continuous rail, not 3 separate rings supported by a thin rim.
# Smooth loft to the shell contours; outer surface one uninterrupted planar face.
spine=cq.Solid.makeLoft([slot_wire(*p) for p in SPINE_STATIONS],ruled=False)
shell=shell.fuse(spine).clean()
# Cut a continuous interior recess behind the rail to expose a flat nut seat.
# Only recess FRONT wall to y=-3, leave rear shell fully intact.
nut_cavity=cq.Workplane('XZ',origin=(0,SPINE_INNER_Y,0)).center(0,SPINE_CENTER_Z).slot2D(SPINE_INTERNAL_LENGTH,SPINE_INTERNAL_WIDTH,angle=90).extrude(-15.2).val()
shell=shell.cut(nut_cavity).clean()
# All 3 through-holes drilled through the same continuous structural mounting face.
for z in FINGER_Z:
 shell=shell.cut(cyl_y(HOLE_DIAM/2,22,SIDE_FACE_Y-5,z))
shell=shell.clean()

# Thumb nut clamps underneath the solid top crown.
tx,ty=THUMB_XY
shell=shell.cut(cq.Solid.makeCylinder(HOLE_DIAM/2,24,cq.Vector(tx,ty,122),cq.Vector(0,0,1)))
# LED reference hole, optional to print or plug.
shell=shell.cut(cq.Solid.makeCylinder(1.6,13,cq.Vector(0,-24.5,123),cq.Vector(0,1,0)))
# Charging port location is provisional, sized only as a service slit.
shell=shell.cut(roundedbox(9,12,4.8,1,(0,18,16)))
# Wrist strap anchor on bottom side; material joins side of case.
shell=shell.fuse(roundedbox(10.5,7.6,9,2,(0,18,9.3)))
shell=shell.cut(cq.Solid.makeCylinder(2.0,14,cq.Vector(-7,19.2,9.3),cq.Vector(1,0,0)))

# Continuous clamshell joining edge; crown belongs to front to keep thumb hole seamless.
front_volume=block((100,100,175),(0,-50,70))
rear_volume=block((100,100,175),(0,50,70))
crown_volume=block((100,100,25),(0,0,137.5)) # z >= 125
front=shell.intersect(front_volume).fuse(shell.intersect(crown_volume)).clean()
rear=shell.intersect(rear_volume).cut(crown_volume).clean()

# Case screw bosses are toward the split plane, outside the actual nut keepouts.
for x in (-CASE_SCREW_X,CASE_SCREW_X):
 for z in CASE_SCREW_Z:
  front=front.fuse(cq.Solid.makeCylinder(3.2,9,cq.Vector(x,-9,z),cq.Vector(0,1,0)))
  rear=rear.fuse(cq.Solid.makeCylinder(3.2,9,cq.Vector(x,0,z),cq.Vector(0,1,0)))
  rear=rear.cut(cq.Solid.makeCylinder(1.18,21,cq.Vector(x,-1,z),cq.Vector(0,1,0)))
  front=front.cut(cq.Solid.makeCylinder(.92,10.2,cq.Vector(x,.5,z),cq.Vector(0,-1,0)))
  rear=rear.cut(cq.Solid.makeCylinder(2.6,6,cq.Vector(x,12,z),cq.Vector(0,1,0)))
front=front.clean();rear=rear.clean()

# Reference switch geometry (NOT for printing); inner nut diameter assumes 18mm.
def switch_side(z):
 cap=cyl_y(BUTTON_HEAD_DIAM/2,5.2,SIDE_FACE_Y-5.2,z)
 barrel=cyl_y(5.94,SWITCH_TOTAL_LENGTH-7.3,SIDE_FACE_Y,z)
 nut=cyl_y(9,2.5,SPINE_INNER_Y,z).cut(cyl_y(6.2,2.5,SPINE_INNER_Y,z))
 return cap.fuse(barrel),nut

barrel_z=CASE_HEIGHT-(SWITCH_TOTAL_LENGTH-7.3)
top_barrel=cq.Solid.makeCylinder(5.94,CASE_HEIGHT-barrel_z,cq.Vector(tx,ty,barrel_z),cq.Vector(0,0,1))
top_head=cq.Solid.makeCylinder(BUTTON_HEAD_DIAM/2,5.3,cq.Vector(tx,ty,CASE_HEIGHT),cq.Vector(0,0,1))
top_switch=top_barrel.fuse(top_head)
top_nut=cq.Solid.makeCylinder(9,2.5,cq.Vector(tx,ty,CASE_HEIGHT-WALL-2.5),cq.Vector(0,0,1)).cut(cq.Solid.makeCylinder(6.2,2.5,cq.Vector(tx,ty,CASE_HEIGHT-WALL-2.5),cq.Vector(0,0,1)))

parts={'01_front_shell_integrated_mounts':front,'02_rear_shell':rear}
assy=cq.Assembly(name='Exercise_Handle_V5_Continuous_Button_Spine')
assy.add(front,name='01_FRONT_SHELL_INTEGRATED_RAIL_PRINT',color=cq.Color(.16,.21,.26))
assy.add(rear,name='02_REAR_SHELL_PRINT',color=cq.Color(.27,.32,.37))
for i,z in enumerate(FINGER_Z):
 sw,nut=switch_side(z)
 assy.add(sw,name=f'BUTTON_{i+1}_D17p3_HEAD_REFERENCE',color=cq.Color(.94,.47,.15))
 assy.add(nut,name=f'NUT_{i+1}_D18_REFERENCE_VERIFY',color=cq.Color(.74,.76,.80))
assy.add(top_switch,name='THUMB_BUTTON_REFERENCE',color=cq.Color(.94,.47,.15))
assy.add(top_nut,name='THUMB_NUT_REFERENCE',color=cq.Color(.74,.76,.80))
for n,(sz,pos) in KEEP_OUTS.items():
 color=cq.Color(.16,.68,.33) if 'LiPo' in n else cq.Color(.05,.57,.47) if 'PCF' in n or 'ESP' in n else cq.Color(.25,.44,.80)
 assy.add(block(sz,pos),name=n,color=color)
assy.save(str(ROOT/'Exercise_Handle_Controller_V5_Assembly.step'),exportType='STEP')
for n,p in parts.items():
 exporters.export(p,str(ROOT/'step'/(n+'.step')))
 rot=p.rotate((0,0,0),(1,0,0),90 if n.startswith('01') else -90)
 b=rot.BoundingBox();rot=rot.translate(cq.Vector(-(b.xmin+b.xmax)/2,-(b.ymin+b.ymax)/2,-b.zmin))
 # The rear split plane needs finer tessellation to preserve manifold edges.
 tolerance,angular=(.055,.09) if n.startswith('01') else (.015,.03)
 exporters.export(rot,str(ROOT/'stl'/(n+'.stl')),tolerance=tolerance,angularTolerance=angular)
print('MODEL CHECKS:')
for n,p in parts.items():
 b=p.BoundingBox();print('PART',n,'valid',p.isValid(),'solids',len(p.Solids()),'volume',round(p.Volume(),2),'bbox',tuple(round(q,2) for q in (b.xlen,b.ylen,b.zlen)))
try:
 import trimesh
 for n in parts:
  mesh=trimesh.load(str(ROOT/'stl'/(n+'.stl')),force='mesh')
  print('STL',n,'watertight',mesh.is_watertight,'components',len(mesh.split()),'faces',len(mesh.faces))
  if not mesh.is_watertight or len(mesh.split())!=1: raise RuntimeError('Non-printable STL: '+n)
except Exception as e:print('MESH ERROR',e)
for i,z in enumerate(FINGER_Z):
 sw,nut=switch_side(z)
 print('BUTTON',i+1,'nut / front overlap',round(front.intersect(nut).Volume(),3), 'barrel/front overlap',round(front.intersect(sw).Volume(),3),'head/front overlap',round(front.intersect(cyl_y(8.65,5.2,SIDE_FACE_Y-5.2,z)).Volume(),3))
for n,(dim,pos) in KEEP_OUTS.items():
 print('KEEP_OUT',n,'/shell intersection',round(shell.intersect(block(dim,pos)).Volume(),3))
