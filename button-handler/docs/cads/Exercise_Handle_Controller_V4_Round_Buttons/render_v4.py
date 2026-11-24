"""Visual previews generated from V4 printable CAD. Buttons are hardware references."""
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
import cadquery as cq
from cadquery import exporters
import vtk
ROOT=Path(__file__).resolve().parent
MESH=ROOT/'preview_geometry'
MESH.mkdir(exist_ok=True)
FINGER=(51,75,99)
NAMES=('01_front_shell_three_round_button_mounts','02_rear_palm_shell')
for n in NAMES:
 shape=cq.importers.importStep(str(ROOT/'step'/(n+'.step'))).val()
 exporters.export(shape,str(MESH/(n+'.stl')),tolerance=.09,angularTolerance=.14)

def actor(name,color,offset=(0,0,0),opacity=1):
 rdr=vtk.vtkSTLReader();rdr.SetFileName(str(MESH/(name+'.stl')))
 norms=vtk.vtkPolyDataNormals();norms.SetInputConnection(rdr.GetOutputPort());norms.ConsistencyOn();norms.AutoOrientNormalsOn();norms.SplittingOff();norms.SetFeatureAngle(75)
 mapper=vtk.vtkPolyDataMapper();mapper.SetInputConnection(norms.GetOutputPort())
 a=vtk.vtkActor();a.SetMapper(mapper);a.SetPosition(*offset)
 p=a.GetProperty();p.SetColor(*color);p.SetAmbient(.25);p.SetDiffuse(.67);p.SetSpecular(.26);p.SetSpecularPower(32);p.SetOpacity(opacity)
 return a

def cylinder(radius,height,center,color,top=False):
 src=vtk.vtkCylinderSource();src.SetRadius(radius);src.SetHeight(height);src.SetResolution(80)
 mapper=vtk.vtkPolyDataMapper();mapper.SetInputConnection(src.GetOutputPort());a=vtk.vtkActor();a.SetMapper(mapper)
 if top:a.SetOrientation(90,0,0)
 a.SetPosition(*center);a.GetProperty().SetColor(*color);a.GetProperty().SetSpecular(.32);a.GetProperty().SetSpecularPower(22)
 return a

def box(sz,ctr,color):
 cube=vtk.vtkCubeSource();cube.SetXLength(sz[0]);cube.SetYLength(sz[1]);cube.SetZLength(sz[2]);cube.SetCenter(*ctr)
 mapper=vtk.vtkPolyDataMapper();mapper.SetInputConnection(cube.GetOutputPort());a=vtk.vtkActor();a.SetMapper(mapper)
 a.GetProperty().SetColor(*color);a.GetProperty().SetOpacity(.82);return a

def render(mode):
 ren=vtk.vtkRenderer();ren.SetBackground(.958,.970,.983)
 win=vtk.vtkRenderWindow();win.SetOffScreenRendering(True);win.SetSize(760,820);win.AddRenderer(ren)
 frontoff=(0,-24,0) if mode=='exploded' else (0,0,0)
 rearoff=(0,26,0) if mode=='exploded' else (0,0,0)
 ren.AddActor(actor(NAMES[0],(.17,.20,.24),frontoff))
 ren.AddActor(actor(NAMES[1],(.26,.30,.34),rearoff))
 for z in FINGER:
  # Head reference Ø17.3 with curved crown; looks like the supplied black dome pushbutton.
  dy=frontoff[1]
  ren.AddActor(cylinder(8.65,5.2,(0,-21.95+dy,z),(.92,.43,.15)))
  ren.AddActor(cylinder(6.7,.6,(0,-24.65+dy,z),(.99,.54,.23)))
 ren.AddActor(cylinder(8.65,5.3,(0,-2.8,141.65),(.95,.47,.17),True))
 if mode=='exploded':
  for sz,ctr,c in [((22,7,40),(0,6,80),(.13,.65,.29)),((24,7,20),(0,5.3,42),(.04,.51,.36)),((22,8,12),(0,5.3,119),(.04,.65,.53)),((13,7,8),(0,-1.5,15),(.24,.46,.79))]:ren.AddActor(box(sz,ctr,c))
 light=vtk.vtkLight();light.SetPosition(-120,-200,270);light.SetIntensity(1.2);ren.AddLight(light)
 ren.ResetCamera();cam=ren.GetActiveCamera();cam.ParallelProjectionOn()
 if mode=='front':cam.SetPosition(0,-280,100);cam.SetFocalPoint(0,0,71);cam.SetViewUp(0,0,1);cam.SetParallelScale(90)
 elif mode=='back':cam.SetPosition(0,280,95);cam.SetFocalPoint(0,0,71);cam.SetViewUp(0,0,1);cam.SetParallelScale(90)
 elif mode=='exploded':cam.SetPosition(170,-305,190);cam.SetFocalPoint(0,0,70);cam.SetViewUp(0,0,1);cam.SetParallelScale(110)
 else:cam.SetPosition(160,-310,190);cam.SetFocalPoint(0,0,70);cam.SetViewUp(0,0,1);cam.SetParallelScale(94)
 win.Render();flt=vtk.vtkWindowToImageFilter();flt.SetInput(win);flt.SetInputBufferTypeToRGB();flt.ReadFrontBufferOff();flt.Update()
 out=ROOT/f'preview_{mode}.png';w=vtk.vtkPNGWriter();w.SetFileName(str(out));w.SetInputConnection(flt.GetOutputPort());w.Write();win.Finalize()
 print(mode,out.stat().st_size)
for mode in ['perspective','front','back','exploded']:render(mode)
canvas=Image.new('RGB',(1440,1090),(250,251,253));d=ImageDraw.Draw(canvas)
fbase='/usr/share/fonts/truetype/dejavu/';fhead=ImageFont.truetype(fbase+'DejaVuSans-Bold.ttf',29);fmid=ImageFont.truetype(fbase+'DejaVuSans.ttf',17);fcap=ImageFont.truetype(fbase+'DejaVuSans-Bold.ttf',17)
d.text((27,22),'EXERCISE HANDLE  /  V4 ROUND BUTTONS',font=fhead,fill=(35,47,60))
d.text((27,67),'3 finger-mounted Ø12 mm switches + 1 top thumb switch  |  Ø17.3 mm heads  |  nuts inside',font=fmid,fill=(85,101,112))
def panel(x,y,w,h,title,key):
 d.rounded_rectangle((x,y,x+w,y+h),radius=12,fill=(242,246,250),outline=(215,225,230),width=2)
 d.text((x+14,y+10),title,font=fcap,fill=(39,50,62))
 im=Image.open(ROOT/f'preview_{key}.png').convert('RGB');im.thumbnail((w-20,h-50));canvas.paste(im,(x+(w-im.width)//2,y+35))
panel(20,106,687,462,'ASSEMBLED: 4 ROUND BUTTONS','perspective')
panel(735,106,684,462,'FRONT: 3 FINGER BUTTONS','front')
panel(20,585,687,480,'REAR: CONTOURED PALM GRIP','back')
panel(735,585,684,480,'EXPLODED: 2 SHELLS + ELECTRONICS SPACES','exploded')
canvas.save(ROOT/'Exercise_Handle_V4_Round_Buttons_Preview.png')
