"""V4 CAD source: ergonomic handle for FOUR Ø12mm panel-mount ROUND buttons.
Three finger buttons + one top thumb button, all retained by inner nuts.
All dimensions millimetres.  ESP-01S / PCF8574 / 1S LiPo are keep-out references,
NOT measured electronic components. Requires CadQuery and pythonocc/OCP.
"""
from pathlib import Path
import cadquery as cq
from cadquery import exporters
ROOT=Path(__file__).resolve().parent
for p in ('step','stl'): (ROOT/p).mkdir(parents=True,exist_ok=True)

# Selected user switch drawing: 12mm mounting hole, 17.3mm head,
# about 21mm total length. Thread/nut dimensions not fully specified.
CASE_HEIGHT=139.0
WALL=2.8
FINGER_Z=(51.0,75.0,99.0)  # ring, middle, index, 24mm pitch
HOLE_D=12.3                 # nominal Ø12 plus 0.3mm FDM clearance
HEAD_D=17.3
SWITCH_TOTAL_L=21.0
SWITCH_PROTRUSION=7.3      # approximate from user drawing; verify against part
SIDE_PAD_R=11.6            # external support, full 24mm-diameter pad
SIDE_CUT_R=10.0            # clearance for nut & inside flat seating zone
SIDE_FACE_Y=-19.35         # frontwards-facing plane
SIDE_MOUNT_T=3.0           # actual material thickness under nut
SIDE_INNER_Y=SIDE_FACE_Y+SIDE_MOUNT_T
THUMB_XY=(0.0,-2.8)
CASE_SCREW_X=11.7
CASE_SCREW_Z=(24.0,117.0)  # away from nut clearance discs

KEEP_OUTS={
 'LiPo_1S_22x7x40_DIMENSION_PLACEHOLDER':((22,7,40),(0,6,80)),
 'ESP01S_24x7x20_DIMENSION_PLACEHOLDER':((24,7,20),(0,5.3,42)),
 'PCF8574_22x8x12_DIMENSION_PLACEHOLDER':((22,8,12),(0,5.3,119)),
 '3V3_buckboost_13x7x8_REQUIRED':((13,7,8),(0,-1.5,15)),
}
STATIONS=[
 (0.0,16.0,15.8,0.0),(8.0,17.1,17.0,0.0),(26.0,17.8,18.3,0.0),
 (39.0,18.1,18.5,0.25),(51.0,18.5,17.8,0.55),(63.0,19.1,18.6,-0.1),
 (76.0,19.2,17.7,0.50),(89.0,19.9,18.8,0.30),(101.0,20.1,18.1,0.75),
 (114.0,20.0,18.8,0.65),(126.0,19.4,18.2,1.15),(139.0,17.9,16.8,1.1),
]
def at(z):
 if z<=STATIONS[0][0]:return STATIONS[0][1:]
 for a,b in zip(STATIONS,STATIONS[1:]):
  if a[0]<=z<=b[0]:
   f=(z-a[0])/(b[0]-a[0]);return tuple(a[k]+(b[k]-a[k])*f for k in range(1,4))
 return STATIONS[-1][1:]
def loft(stations):
 rings=[cq.Workplane('XY').ellipse(rx,ry).val().translate(cq.Vector(0,cy,z)) for z,rx,ry,cy in stations]
 return cq.Solid.makeLoft(rings,ruled=False)
def block(sz,loc):return cq.Workplane('XY').box(*sz).val().translate(cq.Vector(*loc))
def rndbox(w,d,h,r,xyz):
 return cq.Workplane('XY').box(w,d,h).edges('|Y').fillet(r).val().translate(cq.Vector(*xyz))
def cyl_y(r,length,y,z):return cq.Solid.makeCylinder(r,length,cq.Vector(0,y,z),cq.Vector(0,1,0))

outer=loft(STATIONS)
inner_z=[WALL,10,25,39,51,63,76,89,101,114,126,CASE_HEIGHT-WALL]
inner=loft([(z,at(z)[0]-WALL,at(z)[1]-WALL,at(z)[2]) for z in inner_z])
shell=outer.cut(inner)

# Recess original curved wall locally and replace it with a 3 mm-thick,
# planar mounting disk. Nuts seat FLAT behind the disk (no curved shell).
# Disk Ø24; holes Ø12.3.  Nut clearance behind = ø20 x approx 11mm.
for z in FINGER_Z:
 shell=shell.cut(cyl_y(SIDE_CUT_R,29,-28.0,z))
 pad=cyl_y(SIDE_PAD_R,SIDE_MOUNT_T,SIDE_FACE_Y,z)
 shell=shell.fuse(pad)
 shell=shell.cut(cyl_y(HOLE_D/2,26,-28.0,z))

# Top switch: its nut seats against the underside of the uninterrupted crown.
tx,ty=THUMB_XY
shell=shell.cut(cq.Solid.makeCylinder(HOLE_D/2,24,cq.Vector(tx,ty,122),cq.Vector(0,0,1)))
# Optional status LED 3.2 mm hole
shell=shell.cut(cq.Solid.makeCylinder(1.6,13,cq.Vector(0,-24.5,123),cq.Vector(0,1,0)))
# General bottom service slit; charge connector fit is NOT verified.
shell=shell.cut(rndbox(9,12,4.8,1,(0,18,16)))
# wrist strap lug
shell=shell.fuse(rndbox(10.5,7.6,9,2,(0,18,9.3)))
shell=shell.cut(cq.Solid.makeCylinder(2,14,cq.Vector(-7,19.2,9.3),cq.Vector(1,0,0)))

# Split through mid-plane, but retain uninterrupted top crown on FRONT half.
front_half=block((100,100,175),(0,-50,70));rear_half=block((100,100,175),(0,50,70))
crown=block((100,100,25),(0,0,137.5)) # z>=125
front=shell.intersect(front_half).fuse(shell.intersect(crown))
rear=shell.intersect(rear_half).cut(crown)
# Case screws sit away from 3 side-button washer/nut zones.
for x in (-CASE_SCREW_X,CASE_SCREW_X):
 for z in CASE_SCREW_Z:
  front=front.fuse(cq.Solid.makeCylinder(3.2,9,cq.Vector(x,-9,z),cq.Vector(0,1,0)))
  rear=rear.fuse(cq.Solid.makeCylinder(3.2,9,cq.Vector(x,0,z),cq.Vector(0,1,0)))
  rear=rear.cut(cq.Solid.makeCylinder(1.18,21,cq.Vector(x,-1,z),cq.Vector(0,1,0)))
  front=front.cut(cq.Solid.makeCylinder(.92,10.2,cq.Vector(x,.5,z),cq.Vector(0,-1,0)))
  rear=rear.cut(cq.Solid.makeCylinder(2.6,6,cq.Vector(x,12,z),cq.Vector(0,1,0)))

# Reference hardware: bodies and nuts are nonprintable reference geometry only.
# Nut outer diameter shown 18 mm and length 2.5 mm, pending actual measurements.
def switch_side(z):
 # axis runs from negative y to positive y
 # reference shoulder is approx 7.3mm beyond panel
 cap=cyl_y(HEAD_D/2,5.2,SIDE_FACE_Y-5.2,z)
 barrel=cyl_y(5.94,SWITCH_TOTAL_L-SWITCH_PROTRUSION,SIDE_FACE_Y,z)
 nut=cyl_y(9,2.5,SIDE_INNER_Y,z).cut(cyl_y(6.2,2.5,SIDE_INNER_Y,z))
 return cap.fuse(barrel),nut
# Top hardware reference
barrel_z=CASE_HEIGHT-(SWITCH_TOTAL_L-SWITCH_PROTRUSION)
top_barrel=cq.Solid.makeCylinder(5.94,CASE_HEIGHT-barrel_z,cq.Vector(tx,ty,barrel_z),cq.Vector(0,0,1))
top_head=cq.Solid.makeCylinder(HEAD_D/2,5.3,cq.Vector(tx,ty,CASE_HEIGHT),cq.Vector(0,0,1))
top_switch=top_barrel.fuse(top_head)
top_nut=cq.Solid.makeCylinder(9,2.5,cq.Vector(tx,ty,CASE_HEIGHT-WALL-2.5),cq.Vector(0,0,1)).cut(cq.Solid.makeCylinder(6.2,2.5,cq.Vector(tx,ty,CASE_HEIGHT-WALL-2.5),cq.Vector(0,0,1)))

parts={'01_front_shell_three_round_button_mounts':front,'02_rear_palm_shell':rear}
assy=cq.Assembly(name='Exercise_Handle_Controller_V4_Round_Panel_Buttons')
assy.add(front,name='01_FRONT_SHELL_PRINT',color=cq.Color(.17,.21,.25))
assy.add(rear,name='02_REAR_SHELL_PRINT',color=cq.Color(.25,.30,.35))
for i,z in enumerate(FINGER_Z):
 sw,nut=switch_side(z)
 assy.add(sw,name=f'SIDE_BUTTON_{i+1}_D12_THREAD_D17p3_HEAD_REFERENCE',color=cq.Color(.95,.46,.14))
 assy.add(nut,name=f'SIDE_NUT_{i+1}_18mm_REFERENCE_VERIFY_SIZE',color=cq.Color(.75,.76,.77))
assy.add(top_switch,name='TOP_THUMB_SWITCH_REFERENCE',color=cq.Color(.95,.46,.14))
assy.add(top_nut,name='TOP_THUMB_NUT_REFERENCE',color=cq.Color(.75,.76,.77))
for name,(dims,pos) in KEEP_OUTS.items():
 color=cq.Color(.16,.68,.33) if 'LiPo' in name else cq.Color(.1,.51,.39) if 'ESP' in name else cq.Color(.1,.65,.55) if 'PCF' in name else cq.Color(.21,.42,.79)
 assy.add(block(dims,pos),name=name,color=color)
assy.save(str(ROOT/'Exercise_Handle_Controller_V4_Assembly.step'),exportType='STEP')
for name,part in parts.items():
 exporters.export(part,str(ROOT/'step'/f'{name}.step'))
 rot=part.rotate((0,0,0),(1,0,0),90 if name.startswith('01') else -90)
 bb=rot.BoundingBox()
 rot=rot.translate(cq.Vector(-(bb.xmin+bb.xmax)/2,-(bb.ymin+bb.ymax)/2,-bb.zmin))
 exporters.export(rot,str(ROOT/'stl'/f'{name}.stl'),tolerance=.05,angularTolerance=.08)
print('SHAPES')
for name,part in parts.items():
 b=part.BoundingBox()
 print(name,part.isValid(),len(part.Solids()),round(part.Volume()),'bbox',tuple(round(v,2) for v in (b.xlen,b.ylen,b.zlen)))
try:
 import trimesh
 for name in parts:
  m=trimesh.load(str(ROOT/'stl'/f'{name}.stl'),force='mesh')
  print('MESH',name,'watertight',m.is_watertight,'components',len(m.split()),'faces',len(m.faces))
except Exception as e:print(e)
for name,(dims,pos) in KEEP_OUTS.items():
 print('keepout vs case',name,round(shell.intersect(block(dims,pos)).Volume(),2))
for i,z in enumerate(FINGER_Z):
 sw,nut=switch_side(z)
 print('switch clearance',i+1,'nut vs FRONT',round(front.intersect(nut).Volume(),2),'button body vs rear',round(rear.intersect(sw).Volume(),2))
