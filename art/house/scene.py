"""The house on the home card, modelled in code and rendered with Blender. See README.md.

python scene.py <variant:light,...> <width> <samples> <absolute output folder>

Also writes paths.json: where the cables and labels are, as shares of the picture's width and height.
"""
import bpy,math,random,json,sys
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view as w2c
random.seed(7)
args=sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else sys.argv[1:]
jobs=[j.split(':') for j in args[0].split(',')]; W=int(args[1]); SMP=int(args[2]); OUT=args[3]
bpy.ops.wm.read_factory_settings(use_empty=True)
S=bpy.context.scene; col=S.collection
def hexc(h):
    c=[int(h[i:i+2],16)/255 for i in (1,3,5)]
    return [x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4 for x in c]+[1]
def mat(name,c,r=.6,m=0,bump=0,scale=40,var=0,coat=0,emit=None,es=0):
    M=bpy.data.materials.new(name);M.use_nodes=True;n=M.node_tree.nodes;l=M.node_tree.links;b=n['Principled BSDF']
    b.inputs['Base Color'].default_value=hexc(c);b.inputs['Roughness'].default_value=r;b.inputs['Metallic'].default_value=m;b.inputs['Coat Weight'].default_value=coat
    if emit:b.inputs['Emission Color'].default_value=hexc(emit);b.inputs['Emission Strength'].default_value=es
    if bump or var:
        t=n.new('ShaderNodeTexCoord');z=n.new('ShaderNodeTexNoise');z.inputs['Scale'].default_value=scale;z.inputs['Detail'].default_value=6;l.new(t.outputs['Object'],z.inputs['Vector'])
        if bump:u=n.new('ShaderNodeBump');u.inputs['Strength'].default_value=bump;u.inputs['Distance'].default_value=.02;l.new(z.outputs['Fac'],u.inputs['Height']);l.new(u.outputs['Normal'],b.inputs['Normal'])
        if var:
            x=n.new('ShaderNodeHueSaturation');x.inputs['Color'].default_value=hexc(c);k=n.new('ShaderNodeMapRange');k.inputs['To Min'].default_value=1-var;k.inputs['To Max'].default_value=1+var;k.inputs['From Min'].default_value=.3;k.inputs['From Max'].default_value=.7;l.new(z.outputs['Fac'],k.inputs['Value']);l.new(k.outputs['Result'],x.inputs['Value']);l.new(x.outputs['Color'],b.inputs['Base Color'])
    return M
wall=mat('wall','#dddad4',.85,bump=.08,scale=60,var=.03);conc=mat('conc','#a9a7a2',.8,bump=.12,scale=9,var=.09);pave=mat('pave','#bdbab4',.75,bump=.08,scale=14,var=.06)
dark=mat('dark','#25282b',.45,.3);roof=mat('roof','#303437',.5,.35);frame=mat('frame','#16181a',.35,.5);wood=mat('wood','#8d6a49',.55,var=.18,scale=5);oak=mat('oak','#a98a68',.5,var=.1,scale=6)
white=mat('white','#eceded',.35);steel=mat('steel','#8b9094',.35,.8);cell=mat('cell','#0d1420',.12,.2,coat=1);line=mat('line','#5b6570',.4,.6);sofa=mat('sofa','#6f6c68',.95);rug=mat('rug','#b9ab98',1);inner=mat('inner','#d8d1c6',.9)
grass=mat('grass','#626b4e',1,bump=.6,scale=70,var=.25);leafA=mat('leafA','#5b7048',.6,var=.2);leafB=mat('leafB','#76875a',.6,var=.2);bark=mat('bark','#74675a',.9,bump=.4);soil=mat('soil','#4c4139',1)
paint=mat('paint','#a9b3b8',.3,.35,coat=1);cladd=mat('cladd','#1d2023',.7);cglass=mat('cglass','#0c0f12',.06,.1,coat=1);tyre=mat('tyre','#121314',.8)
lampm=mat('lampm','#fff3e0',.5,emit='#ffc98a',es=0);led=mat('led','#fff3e0',.5,emit='#ffcf98',es=0);ok=mat('ok','#5fe0a0',.5,emit='#5fe0a0',es=3)
def glassm():
    M=bpy.data.materials.new('glass');M.use_nodes=True;n=M.node_tree.nodes;l=M.node_tree.links;n.clear();o=n.new('ShaderNodeOutputMaterial');m=n.new('ShaderNodeMixShader');t=n.new('ShaderNodeBsdfTransparent');g=n.new('ShaderNodeBsdfGlossy');f=n.new('ShaderNodeLayerWeight')
    t.inputs['Color'].default_value=(.8,.86,.87,1);g.inputs['Roughness'].default_value=.02;f.inputs['Blend'].default_value=.12;l.new(f.outputs[0],m.inputs[0]);l.new(t.outputs[0],m.inputs[1]);l.new(g.outputs[0],m.inputs[2]);l.new(m.outputs[0],o.inputs[0]);return M
glass=glassm()
def add(me,m,name='o',bev=0,seg=3,smooth=False):
    o=bpy.data.objects.new(name,me);col.objects.link(o);me.materials.append(m)
    if bev:b=o.modifiers.new('b','BEVEL');b.width=bev;b.segments=seg;b.limit_method='ANGLE'
    if smooth or bev:
        for p in me.polygons:p.use_smooth=True
        if bev:o.modifiers.new('w','WEIGHTED_NORMAL')
    return o
def box(x0,x1,y0,y1,z0,z1,m,bev=.012,par=None):
    v=[(x,y,z) for x in(x0,x1) for y in(y0,y1) for z in(z0,z1)];f=[(0,1,3,2),(4,6,7,5),(0,4,5,1),(2,3,7,6),(0,2,6,4),(1,5,7,3)]
    me=bpy.data.meshes.new('b');me.from_pydata(v,[],f);me.update();o=add(me,m,bev=bev)
    if par:o.parent=par
    return o
def cyl(p,r,h,m,r2=None,axis='Z',seg=32,bev=0):
    bpy.ops.mesh.primitive_cone_add(vertices=seg,radius1=r,radius2=r if r2 is None else r2,depth=h,location=p,rotation={'Z':(0,0,0),'X':(0,math.pi/2,0),'Y':(math.pi/2,0,0)}[axis]);o=bpy.context.object;o.data.materials.append(m)
    for q in o.data.polygons:q.use_smooth=len(q.vertices)<5
    if bev:b=o.modifiers.new('b','BEVEL');b.width=bev;b.segments=3
    return o
def tube(pts,r,m,name='t'):
    c=bpy.data.curves.new(name,'CURVE');c.dimensions='3D';c.bevel_depth=r;c.bevel_resolution=4;s=c.splines.new('POLY');s.points.add(len(pts)-1)
    for i,p in enumerate(pts):s.points[i].co=(*p,1)
    o=bpy.data.objects.new(name,c);col.objects.link(o);c.materials.append(m);return o
G_={}
class group:
    def __init__(s,n):s.n=n
    def __enter__(s):s.b=set(bpy.data.objects)
    def __exit__(s,*a):G_.setdefault(s.n,[]).extend(o for o in bpy.data.objects if o not in s.b)
# ground plate, paving, lawn
def plate(x0,x1,y0,y1,r,z0,z1,m,bev=.03):
    v=[]
    for cx,cy,a in((x1-r,y1-r,0),(x0+r,y1-r,90),(x0+r,y0+r,180),(x1-r,y0+r,270)):
        for i in range(13):t=math.radians(a+i*7.5);v.append((cx+r*math.cos(t),cy+r*math.sin(t)))
    n=len(v);me=bpy.data.meshes.new('p');me.from_pydata([(a,b,z0) for a,b in v]+[(a,b,z1) for a,b in v],[],[tuple(range(n))[::-1],tuple(range(n,2*n))]+[(i,(i+1)%n,n+(i+1)%n,n+i) for i in range(n)]);me.update();return add(me,m,bev=bev)
plate(-6.4,7,-5.2,4.4,.9,-.2,0,conc)
plate(-6.15,-.05,-4.95,-2.75,.6,0,.05,grass,.01);plate(4.7,6.75,-4.95,4.15,.6,0,.05,grass,.01);plate(-6.15,-5.15,-2.6,4.15,.4,0,.05,grass,.01)
for i in range(4):
    for j in range(5):box(.35+i*1.0,1.31+i*1.0,-4.95+j*.96,-4.03+j*.96,0,.035,pave,.012)
for i in range(4):box(-1.55,-.35,-4.9+i*.56,-4.46+i*.56,.03,.09,pave,.012)
# house: ground floor -4.8..0 , y -2..2.6 ; upper box pushed forward
GX0,GX1,GY0,GY1=-4.8,0,-2,2.6;H1=2.75
box(GX0-.1,GX1+.1,GY0-.1,GY1+.1,0,.12,conc);box(GX0,GX1,GY0,GY1,.1,.16,oak,0)
box(GX0,GX1,GY1-.15,GY1,.12,H1,inner);box(GX0,GX0+.15,GY0,GY1,.12,H1,conc);box(GX1-.16,GX1,GY0,GY1,.12,H1,conc)
box(-.95,GX1-.16,GY0+.01,GY0+.15,.12,H1,conc)                       # wall with the inverter
box(-2.05,-.95,GY0+.02,GY0+.1,.12,H1,dark)                    # door
for i in range(11):box(-2.0+i*.093,-1.935+i*.093,GY0-.03,GY0+.03,.14,H1-.04,wood,.006)
box(-1.12,-1.09,GY0-.1,GY0-.07,.85,1.95,steel,.008)
def glaz(x0,x1,y,z0,z1,n):
    box(x0,x1,y-.01,y+.01,z0,z1,glass,0)
    for i in range(n+1):x=x0+(x1-x0)*i/n;box(x-.022,x+.022,y-.045,y+.045,z0,z1,frame,.005)
    for z in(z0,z1):box(x0,x1,y-.045,y+.045,z-.025,z+.025,frame,.005)
glaz(GX0+.15,-2.08,GY0+.06,.18,H1-.05,3)
# living room
box(-4.2,-2.4,.9,1.7,.16,.5,sofa,.08);box(-4.2,-2.4,1.5,1.8,.4,.95,sofa,.09);box(-4.35,-4.1,.9,1.8,.16,.7,sofa,.07);box(-4.4,-2.2,-.9,.7,.16,.175,rug,0);box(-3.7,-2.8,-.35,.2,.42,.47,oak,.02)
for x in(-3.62,-2.88):box(x-.03,x+.03,-.1,-.04,.16,.42,frame,0)
box(-3.9,-2.6,2.38,2.43,1.35,2.15,mat('art','#b98d6a',.9,var=.3,scale=2));cyl((-2.35,1.9,.95),.015,1.6,frame);cyl((-2.35,1.9,1.8),.2,.28,lampm,.13)
box(-1.95,-1.7,.2,2.4,.16,1.0,oak);box(GX0+.2,-.2,-1.6,2.4,H1-.06,H1-.03,led,0) if False else None
# upper floor
UX0,UX1,UY0,UY1,Z0,Z1=-5.15,.45,-2.75,2.7,2.75,5.35
box(UX0,UX1,UY0,UY1,Z0,Z0+.2,wall,.006);box(UX0,UX1,UY0,UY1,Z1-.2,Z1,wall,.006);box(UX0,UX0+.2,UY0,UY1,Z0+.2,Z1-.2,wall,.004);box(UX1-.2,UX1,UY0,UY1,Z0+.2,Z1-.2,wall,.004);box(UX0+.2,UX1-.2,UY1-.15,UY1-.01,Z0+.2,Z1-.2,inner)
F=UY0+.42;box(UX0+.2,UX1-.2,F,UY1-.1,Z0+.2,Z0+.22,oak,0);glaz(UX0+.2,-1.75,F,Z0+.22,Z1-.2,3)
box(-1.75,-1.6,F,UY1,Z0+.2,Z1-.2,inner);box(-1.6,UX1-.2,F+.06,F+.14,Z0+.2,Z1-.2,dark)
n=19
for i in range(n):x=-1.55+i*(1.78/(n-1));box(x-.026,x+.026,F-.1,F+.02,Z0+.2,Z1-.2,wood,.006)
box(UX0+.25,-1.8,UY0+.1,UY0+.115,Z0+.2,Z0+.95,glass,0);box(UX0+.2,-1.75,UY0+.08,UY0+.135,Z0+.95,Z0+.985,frame,.006)
box(-4.5,-2.7,.6,2.4,Z0+.22,Z0+.6,white,.08);box(-4.5,-2.7,2.35,2.5,Z0+.2,Z0+1.35,wood,.03);box(-4.3,-3.65,1.9,2.3,Z0+.6,Z0+.75,white,.06);box(-3.55,-2.9,1.9,2.3,Z0+.6,Z0+.75,white,.06);box(-4.5,-2.7,.6,1.3,Z0+.59,Z0+.64,sofa,.02);cyl((-2.3,2.2,Z0+.95),.13,.22,lampm,.09);box(-2.5,-2.1,2,2.45,Z0+.2,Z0+.75,oak,.02)
for i in range(6):x=UX0+.28+i*.07;box(x,x+.045,F+.12,F+.2,Z0+.24,Z1-.25,rug,.02)
# window in the side wall over the carport
box(UX1-.03,UX1+.012,-.9,.5,3.5,4.7,frame,.01);box(UX1+.005,UX1+.02,-.84,.44,3.56,4.64,cglass,0)
# roof, one slope to the front, with panels
sl=math.radians(17);E=bpy.data.objects.new('roof',None);col.objects.link(E);cy=(UY0+UY1)/2;D=6.0;E.location=(-2.35,cy-.05,Z1+.12+D/2*math.sin(sl));E.rotation_euler=(sl,0,0)
box(-3.05,3.05,-D/2,D/2,-.07,.05,roof,.02,E)
for i in range(17):box(-3.0+i*.375-.01,-3.0+i*.375+.01,-D/2,D/2,.05,.075,roof,.004,E)
me=bpy.data.meshes.new('w');a,b=UY0+.3,UY1-.05;h=lambda y:(y-(cy-.05)+D/2)*math.tan(sl)+Z1+.0
me.from_pydata([(x,y,z) for x in(UX0+.1,UX1-.1) for y,z in((a,Z1-.05),(b,Z1-.05),(b,h(b)),(a,h(a)))],[],[(0,1,2,3),(4,7,6,5),(0,4,5,1),(1,5,6,2),(2,6,7,3),(3,7,4,0)]);me.update();add(me,dark)
PW,PH=1.02,1.72
with group('panels'):
    for i in range(5):
        for j in range(3):
            x=-2.62+i*(PW+.03);y=-2.72+j*(PH+.03);box(x,x+PW,y,y+PH,.12,.155,steel,.004,E);box(x+.012,x+PW-.012,y+.012,y+PH-.012,.15,.16,cell,0,E)
            for k in range(1,6):box(x+PW*k/6-.0022,x+PW*k/6+.0022,y+.02,y+PH-.02,.16,.1612,line,0,E)
            for k in range(1,10):box(x+.02,x+PW-.02,y+PH*k/10-.0022,y+PH*k/10+.0022,.16,.1612,line,0,E)
# carport
box(.1,4.45,-2.5,2.5,2.72,2.9,roof,.02);box(.18,4.37,-2.42,2.42,2.68,2.72,wood,.0)
for y in(-2.3,2.3):box(4.24,4.34,y-.05,y+.05,0,2.7,frame,.01)
box(.1,4.45,2.4,2.5,0,2.7,conc)
for i in range(3):box(1.2+i*1.1,1.26+i*1.1,-2.1,2.1,2.665,2.682,led,0)
# car: a boxy electric one, facing the road
CX,CY=2.35,.15
def prism(prof,hw,m,bev,seg=5):
    n=len(prof);me=bpy.data.meshes.new('pr');me.from_pydata([(CX+s*hw,CY+y,z) for s in(-1,1) for y,z in prof],[],[tuple(range(n)),tuple(range(n,2*n))[::-1]]+[(i,n+i,n+(i+1)%n,(i+1)%n) for i in range(n)]);me.update()
    import bmesh;b=bmesh.new();b.from_mesh(me);bmesh.ops.recalc_face_normals(b,faces=b.faces);b.to_mesh(me);return add(me,m,bev=bev,seg=seg)
def frustum(y0,y1,z0,w0,Y0,Y1,z1,w1,m,bev):
    v=[(CX+s*w0,CY+y,z0) for s in(-1,1) for y in(y0,y1)]+[(CX+s*w1,CY+y,z1) for s in(-1,1) for y in(Y0,Y1)];me=bpy.data.meshes.new('f');me.from_pydata(v,[],[(0,1,3,2),(4,6,7,5),(0,2,6,4),(1,5,7,3),(0,4,5,1),(2,3,7,6)]);me.update();return add(me,m,bev=bev,seg=4)
prism([(-2.08,.3),(-2.16,.46),(-2.14,.8),(-1.98,.93),(-.95,1.03),(2.0,1.06),(2.13,.92),(2.15,.46),(2.06,.3)],.92,paint,.075)
prism([(-2.0,.2),(-2.1,.34),(-2.1,.42),(2.1,.42),(2.1,.34),(2.0,.2)],.9,cladd,.03)
frustum(-1.12,2.0,1.0,.83,-.32,1.72,1.6,.69,cglass,.06);frustum(-.36,1.76,1.585,.695,-.3,1.7,1.635,.67,paint,.02)
for x in(-1,1):
    for y in(-1.36,1.36):
        cyl((CX+x*.83,CY+y,.42),.44,.2,cladd,axis='X',bev=.02);cyl((CX+x*.85,CY+y,.35),.35,.2,tyre,axis='X',bev=.035);cyl((CX+x*.953,CY+y,.35),.23,.012,steel,axis='X')
        for k in range(5):
            a=k*2*math.pi/5;o=box(CX+x*.958-.006,CX+x*.958+.006,CY+y-.018,CY+y+.018,.36,.56,cladd,.003);o.data.transform(__import__('mathutils').Matrix.Translation((0,CY+y,.35))@__import__('mathutils').Matrix.Rotation(a,4,'X')@__import__('mathutils').Matrix.Translation((0,-CY-y,-.35)))
    for y0,y1 in((-.62,.42),(.5,1.5)):box(CX+x*.921-.003,CX+x*.921+.003,CY+y1,CY+y1+.012,.46,1.0,cladd,0)
    box(CX+x*.925-.012,CX+x*.925+.012,CY+.2,CY+.36,.84,.87,cladd,.004);box(CX+x*.98-.09,CX+x*.98+.09,CY-.78,CY-.62,1.04,1.17,paint,.03)
box(CX-.72,CX+.72,CY-2.175,CY-2.13,.7,.735,led,.006);box(CX-.5,CX+.5,CY-2.17,CY-2.12,.44,.56,cladd,.02)
# inverter, meter, pole
IX,IY=-.48,GY0-.02;box(IX-.24,IX+.24,IY-.16,IY,1.15,1.95,white,.05);box(IX-.09,IX+.09,IY-.166,IY-.158,1.7,1.72,ok,0)
MX,MY=5.05,-4.1;box(MX-.06,MX+.06,MY-.02,MY+.1,0,1.0,steel,.01);box(MX-.3,MX+.3,MY-.12,MY+.16,.95,1.85,white,.05);box(MX-.2,MX+.2,MY-.13,MY-.115,1.35,1.7,cglass,.004)
PX,PY=5.95,.6;cyl((PX,PY,3.6),.15,7.2,conc,.1);box(PX-.85,PX+.85,PY-.06,PY+.06,6.75,6.87,steel,.01)
for x in(-.7,0,.7):cyl((PX+x,PY,6.97),.05,.2,white,.035,bev=.01)
# plants: clouds of small leaves
def leaves(c,r,n,m,s=.09,flat=1):
    v=[];f=[]
    for i in range(n):
        d=Vector((random.gauss(0,1),random.gauss(0,1),random.gauss(0,1))).normalized()*(random.random()**.4);p=Vector((c[0]+d.x*r[0],c[1]+d.y*r[1],c[2]+d.z*r[2]))
        a=Vector((random.gauss(0,1),random.gauss(0,1),random.gauss(0,flat))).normalized();b=a.cross(Vector((random.random()-.5,random.random()-.5,1))).normalized();k=s*random.uniform(.6,1.2);j=len(v);v+=[p-a*k,p+b*k*.45,p+a*k,p-b*k*.45];f.append((j,j+1,j+2,j+3))
    me=bpy.data.meshes.new('l');me.from_pydata(v,[],f);me.update();return add(me,m)
for x,y,r in((-5.6,-3.2,.42),(-5.0,-3.55,.34),(-4.3,-3.25,.36),(-3.6,-3.4,.3),(-2.9,-3.2,.34),(-2.25,-3.45,.27),(5.5,-1.5,.36),(6.2,-2.2,.42),(6.1,2.9,.55),(5.4,3.4,.42),(-5.7,1,.38),(-5.65,2.2,.45),(-5.7,3.4,.4)):leaves((x,y,.05+r*.75),(r,r,r*.8),int(2600*r),random.choice([leafA,leafB]),.075)
def ketapang(x,y,h,k):
    tube([(x,y,0),(x+.05,y,h*.4),(x-.03,y+.04,h*.75),(x,y,h)],.055*k,bark)
    for t,r in((.45,1.25),(.62,1.05),(.78,.8),(.92,.5),(1.0,.28)):
        for i in range(9):a=i*2*math.pi/9+t*7;tube([(x,y,h*t-.12),(x+math.cos(a)*r*k*.85,y+math.sin(a)*r*k*.85,h*t+.05)],.014,bark)
        leaves((x,y,h*t+.08),(r*k,r*k,.13),int(2100*r*k),leafA if t<.7 else leafB,.085,.35)
ketapang(-5.55,-1.3+.3,5.2,1.0);ketapang(6.2,3.3,4.2,.85);ketapang(-5.7,3.4,6.2,.95)
# holidays
flame=mat('flame','#ffb340',.5,emit='#ff9a2e',es=14);bamboo=mat('bamboo','#b39a62',.7);green=mat('ketupat','#a9c552',.6,var=.15);gold=mat('gold','#d9a83a',.3,.8);red=mat('red','#c21f1b',.55);redglow=mat('redglow','#c8221c',.5,emit='#ff1a08',es=.0);orange=mat('orange','#ee8a1c',.45);clay=mat('clay','#a4532f',.85);bulbs=mat('bulbs','#fff0cc',.4,emit='#ffc56e',es=6)
FL=[]
def flm(x,y,z,k=1):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16,ring_count=10,radius=.05*k,location=(x,y,z+.05*k));o=bpy.context.object;o.scale=(1,1,1.9);o.data.materials.append(flame)
    L=bpy.data.lights.new('fl','POINT');L.color=(1,.55,.2);L.shadow_soft_size=.05;q=bpy.data.objects.new('fl',L);col.objects.link(q);q.location=(x,y,z+.12*k);FL.append((L,k))
def ball(x,y,z,rx,rz,m,seg=20):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=seg,ring_count=seg//2,radius=1,location=(x,y,z));o=bpy.context.object;o.scale=(rx,rx,rz);o.data.materials.append(m)
    for p in o.data.polygons:p.use_smooth=True
    return o
FY=UY0-.02
with group('raya'):
    for x,y in((-5.6,-4.6),(-4.4,-4.75),(-3.2,-4.75),(-2.0,-4.75),(.12,-4.7),(.12,-3.6),(4.55,-4.75)):
        cyl((x,y,.42),.035,.84,bamboo);cyl((x,y,.86),.085,.13,bamboo,.1);flm(x,y,.93,1.5)
    for i in range(4):
        x=.85+i*.95;z=2.12-.12*(i%2);tube([(x,-2.56,2.72),(x,-2.56,z+.26)],.008,bamboo);o=box(-.2,.2,-.07,.07,-.2,.2,green,.03);o.rotation_euler=(0,math.pi/4,.35);o.location=(x,-2.56,z)
        for k in(-.11,0,.11):
            for s in(1,-1):
                q=box(-.204,.204,-.076,.076,k-.02,k+.02,bamboo,.002);q.rotation_euler=(0,s*math.pi/4,.35);q.location=(x,-2.56,z)
        for s in(-.03,.03):tube([(x+s,-2.56,z-.26),(x+s*2.6,-2.56,z-.58)],.018,green)
    for i in range(27):ball(-5.05+i*.21,FY-.02,2.72-.07*abs(math.sin(i*math.pi/4)),.026,.032,bulbs,10)
with group('cny'):
    def lantern(x,y,z,k=1):
        tube([(x,y,z+.42*k),(x,y,z+.2*k)],.007,gold);ball(x,y,z,.23*k,.19*k,redglow,24)
        for s in(1,-1):cyl((x,y,z+s*.185*k),.09*k,.045*k,gold)
        for a in range(8):
            c=[(x+.234*k*math.sin(t)*math.cos(a*math.pi/4),y+.234*k*math.sin(t)*math.sin(a*math.pi/4),z+.193*k*math.cos(t)) for t in [math.pi*(.12+.76*q/8) for q in range(9)]];tube(c,.006*k,red)
        for d in(-.025,0,.025):tube([(x+d*k,y,z-.2*k),(x+d*k*1.5,y,z-.45*k)],.008*k,gold)
    for i in range(4):lantern(.85+i*.98,-2.56,2.28,1.05)
    for x in(-3.9,-2.9):lantern(x,FY+.14,2.3,.95)
    for x in(-2.35,-.72):
        cyl((x,-2.55,.32),.15,.4,red,.2,bev=.02);cyl((x,-2.55,.5),.205,.05,gold);cyl((x,-2.55,.65),.025,.3,bark);leaves((x,-2.55,.98),(.27,.27,.3),700,leafA,.06)
        for k in range(26):
            a,b=random.random()*6.28,random.uniform(-.9,.9);q=math.sqrt(1-b*b);ball(x+.29*q*math.cos(a),-2.55+.29*q*math.sin(a),.98+.32*b,.036,.036,orange,10)
# On the tree at the road and along the kerb, not on the house: Deepavali and Christmas are not everyone's.
TX,TY,TH,TK=6.2,3.3,4.2,.85
def crown(t):
    # how far its leaves reach at the height t, as in ketapang()
    L=((.42,1.2),(.45,1.25),(.62,1.05),(.78,.8),(.92,.5),(1.03,.12))
    for (t0,r0),(t1,r1) in zip(L,L[1:]):
        if t<=t1:return (r0+(r1-r0)*(t-t0)/(t1-t0))*TK
    return L[-1][1]*TK
def strand(m,turns=7,n=150,r=.034):
    for i in range(n):
        t=.43+.59*i/(n-1);a=i/(n-1)*turns*2*math.pi;R=crown(t);ball(TX+R*math.cos(a),TY+R*math.sin(a),TH*t+.1,r,r,m[i%len(m)],8)
def glow(c,e):
    for t in(.55,.85):
        L=bpy.data.lights.new('tr','POINT');L.color=c;L.shadow_soft_size=.5;q=bpy.data.objects.new('tr',L);col.objects.link(q);q.location=(TX-.9,TY-1.0,TH*t);FL.append((L,e))
with group('dee'):
    def diya(x,y,z,k=1):cyl((x,y,z+.035*k),.05*k,.07*k,clay,.1*k,bev=.01);flm(x,y,z+.07*k,.8*k)
    strand([mat('ds1','#ffb84a',.4,emit='#ffae3a',es=6),mat('ds2','#ff8a2a',.4,emit='#ff7a1a',es=6)]);glow((1,.6,.25),3)
    for i in range(12):diya(-5.55+i*.98,-4.78,.05,1.25)
    for i in range(5):diya(6.45,-4.1+i*1.15,.05,1.25)
with group('mer'):
    X0,Y0=-4.7,-4.35;cyl((X0,Y0,2.5),.045,5,white,.03);ball(X0,Y0,5.04,.07,.07,gold)
    FW,FH,ZT=2.3,1.2,4.9;wave=lambda u:.1*math.sin(u*7.5)*min(1,u*3);ang=math.radians(12)
    def fp(u,v,off=0):y=wave(u)-off;x=u*FW;return(X0+.05+x*math.cos(ang)-y*math.sin(ang),Y0+x*math.sin(ang)+y*math.cos(ang),ZT-v*FH-.05*u)
    fr,fw,fb,fy=mat('fr','#c8141e',.8),mat('fw','#f2f2ef',.8),mat('fb','#0c1f6b',.8),mat('fy','#ffc81f',.7)
    def sheet(u0,u1,v0,v1,m,off=0,n=40):
        v=[];f=[]
        for i in range(n+1):u=u0+(u1-u0)*i/n;v+=[fp(u,v0,off),fp(u,v1,off)]
        for i in range(n):f.append((2*i,2*i+1,2*i+3,2*i+2))
        me=bpy.data.meshes.new('s');me.from_pydata(v,[],f);me.update();o=add(me,m,smooth=True)
    for i in range(14):sheet(0,1,i/14,(i+1)/14,fr if i%2==0 else fw)
    sheet(0,.5,0,8/14,fb,.006,24)
    def poly(pts,off):
        me=bpy.data.meshes.new('y');c=(sum(p[0] for p in pts)/len(pts),sum(p[1] for p in pts)/len(pts));n=len(pts);me.from_pydata([fp(*p,off) for p in pts]+[fp(*c,off)],[],[(i,(i+1)%n,n) for i in range(n)]);me.update();add(me,fy)
    asp=FW/FH;H=8/14;cu,cv=.19,H/2;R1,R2=.42*H,.365*H
    out=[];inn=[]
    for i in range(33):
        a=math.radians(38+i*(284/32));out.append((cu+R1*math.cos(a)/asp,cv+R1*math.sin(a)));
    p0,p1=out[0],out[-1];dx=.105*H;b0=math.atan2(p0[1]-cv,(p0[0]-cu)*asp-dx);rr=math.hypot(p0[1]-cv,(p0[0]-cu)*asp-dx)
    for i in range(33):a=b0+(2*math.pi-2*b0)*i/32;inn.append((cu+(dx+rr*math.cos(a))/asp,cv+rr*math.sin(a)))
    me=bpy.data.meshes.new('cr');me.from_pydata([fp(*p,.012) for p in out]+[fp(*p,.012) for p in inn],[],[(i,i+1,34+i,33+i) for i in range(32)]);me.update();add(me,fy)
    poly([(.335+(.27 if k%2==0 else .13)*H*math.cos(math.pi*k/14)/asp,cv+(.27 if k%2==0 else .13)*H*math.sin(math.pi*k/14)) for k in range(28)],.012)
with group('xmas'):
    strand([mat('x'+c,c,.4,emit=c,es=5) for c in('#ffc56e','#ff4a3a','#59d66b','#ffc56e','#4aa3ff')]);glow((1,.75,.45),3)
    xr,xg=mat('xr','#c8202a',.25,.3,coat=1),mat('xgold','#e0b040',.25,.7)
    for k in range(26):
        t=random.uniform(.44,.95);R=crown(t)*.97;a=random.uniform(2.6,6.2);ball(TX+R*math.cos(a),TY+R*math.sin(a),TH*t,.075,.075,(xr,xg)[k%2],14)
    ca,sa=math.cos(math.radians(28)),math.sin(math.radians(28));R=lambda q:.3 if q%2==0 else .125
    me=bpy.data.meshes.new('st');me.from_pydata([(TX+R(q)*math.sin(math.pi*q/5)*ca,TY+R(q)*math.sin(math.pi*q/5)*sa-.05,TH+.5+R(q)*math.cos(math.pi*q/5)) for q in range(10)]+[(TX+.06*sa,TY-.12,TH+.5),(TX,TY+.03,TH+.5)],[],[(q,(q+1)%10,10) for q in range(10)]+[((q+1)%10,q,11) for q in range(10)]);me.update();add(me,mat('star','#ffd45a',.4,emit='#ffc93a',es=6))
    for x,y,k,c,d in((6.0,1.95,.36,xr,xg),(6.42,2.0,.28,xg,xr),(6.38,1.55,.24,mat('xgr','#2f7d4a',.4),xg)):
        box(x-k/2,x+k/2,y-k/2,y+k/2,.03,.03+k,c,.02)
        for w,h in((.03,k/2+.006),(k/2+.006,.03)):box(x-w,x+w,y-h,y+h,.03,.036+k,d,.004)
# camera
cd=bpy.data.cameras.new('c');cam=bpy.data.objects.new('c',cd);col.objects.link(cam);S.camera=cam;T=Vector((.75,-.4,3.0));az,el,d=math.radians(28),math.radians(24),46
cam.location=T+Vector((math.sin(az)*math.cos(el),-math.cos(az)*math.cos(el),math.sin(el)))*d;cam.rotation_euler=(T-cam.location).to_track_quat('-Z','Y').to_euler();cd.sensor_width=36;cd.lens=36*d/19.2;cd.clip_end=200
S.render.resolution_x=W;S.render.resolution_y=int(W*.72);S.render.film_transparent=True;S.render.image_settings.file_format='PNG';S.render.image_settings.color_mode='RGBA'
bpy.context.view_layer.update()
rp=lambda x,y:tuple(E.matrix_world@Vector((x,y,.19)))
G={'solar':[rp(-1.6,-.1),rp(2.88,-.1),rp(2.88,-3.02),(.47,UY0-.03,Z1+.02),(.47,UY0-.03,Z0-.03),(IX,UY0+.0,Z0-.03),(IX,IY-.17,Z0-.06),(IX,IY-.17,1.95)],
'home':[(IX-.24,IY-.1,1.5),(-1.0,IY-.08,1.5),(-2.3,IY-.03,1.5),(-3.3,IY+.02,1.5)],
'grid':[(IX,IY-.16,1.15),(IX,IY-.16,.05),(IX,MY-.45,.05),(MX,MY-.45,.05),(MX,MY-.14,.05),(MX,MY-.14,.95)],
'cable':[(MX,MY+.02,1.85)]+[(MX+(PX-.7-MX)*t,MY+(PY-MY)*t,1.85+(7.05-1.85)*t-.9*math.sin(math.pi*t)) for t in(.1,.2,.3,.4,.5,.6,.7,.8,.9,1)]+[(PX-.7+t*3.4,PY+t*2.6,7.05-.5*math.sin(math.pi*t*.6)) for t in(.25,.5,.75,1)],
'a_solar':[rp(-.9,1.1)],'a_home':[(-3.6,GY0,2.0)],'a_grid':[(MX,MY-.13,1.55)],'a_meter':[(MX,MY-.13,1.55)],'a_inv':[(IX,IY-.17,1.55)],'a_pole':[(PX,PY,6.9)]}
json.dump({k:[[round(c,5) for c in (lambda p:(p.x,1-p.y))(w2c(S,cam,Vector(q)))] for q in v] for k,v in G.items()},open(OUT+'/paths.json','w'))
# light
S.render.engine='CYCLES';C=S.cycles;C.samples=SMP;C.use_denoising=True;C.denoiser='OPENIMAGEDENOISE';C.max_bounces=8;C.transparent_max_bounces=16;C.use_adaptive_sampling=True;C.sample_clamp_indirect=6
p=bpy.context.preferences.addons['cycles'].preferences;p.compute_device_type='METAL';p.get_devices()
for q in p.devices:q.use=q.type=='METAL'
S.render.use_persistent_data=True;C.device='GPU';S.view_settings.view_transform='AgX';S.view_settings.look='AgX - Medium High Contrast'
wd=bpy.data.worlds.new('w');S.world=wd;wd.use_nodes=True;bg=wd.node_tree.nodes['Background']
def light(kind,name,e,c,loc=(0,0,0),rot=None,size=1):
    L=bpy.data.lights.new(name,kind);L.color=hexc(c)[:3];L.energy=e;o=bpy.data.objects.new(name,L);col.objects.link(o);o.location=loc
    if rot:o.rotation_euler=Vector(rot).to_track_quat('-Z','Y').to_euler()
    if kind=='SUN':L.angle=size
    elif kind=='AREA':L.shape='RECTANGLE';L.size,L.size_y=size
    else:L.shadow_soft_size=size
    return o
sun=light('SUN','sun',1,'#ffffff',rot=(1,1,-1),size=.03);fill=light('AREA','fill',1,'#ffffff',(-14,-16,16),(14,16,-14),(14,14))
rooms=[light('AREA','r1',1,'#ffbf80',(-3.2,.4,H1-.12),(0,0,-1),(2.6,3)),light('AREA','r2',1,'#ffbf80',(-3.3,.3,Z1-.28),(0,0,-1),(2.8,3)),light('AREA','r3',1,'#ffcf9a',(2.3,0,2.6),(0,0,-1),(2.4,3.6))]
spots=[light('POINT',f's{i}',1,'#ffbf80',l,size=.05) for i,l in enumerate([(-1.5,-2.35,2.6),(-3.4,-2.45,2.6),(-5.5,-1.35,.35),(5.4,-1.9,.5)])]
#        world colour,strength, sun energy,colour,direction,softness, fill, rooms, spots, lamp emission, exposure
ST={'day':('#cfe0f2',.95,4.2,'#fff1dc',(.75,1,-1.25),.035,500,60,0,3,.12),
'dusk':('#9a93b8',.5,2.8,'#ff9a5c',(1.4,.75,-.5),.05,320,230,22,12,.25),
'night':('#4a6396',.34,.75,'#a9c2ff',(.75,1,-1.1),.06,170,210,24,12,.45),
'grey':('#c3ccd3',.85,.5,'#e8eef2',(.3,.6,-1.6),.9,500,150,4,7,-.12)}
for var,s in jobs:
    for k,os in G_.items():
        for o in os:o.hide_render=(var=='nosolar') if k=='panels' else k!=var
    nightish=s in('night','dusk')
    redglow.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value=.35 if nightish else .1
    for L,k in FL:L.energy=(5 if nightish else 1.2)*k
    wc,ws,se,sc,sd,sa,fe,re,pe,le,ex=ST[s];bg.inputs[0].default_value=hexc(wc);bg.inputs[1].default_value=ws;sun.data.energy=se;sun.data.color=hexc(sc)[:3];sun.data.angle=sa;sun.rotation_euler=Vector(sd).to_track_quat('-Z','Y').to_euler();fill.data.energy=fe;fill.data.color=hexc(wc)[:3]
    for r,k in zip(rooms,(1,1,.55)):r.data.energy=re*k
    for r in spots:r.data.energy=pe
    for m in(lampm,led):m.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value=le
    S.view_settings.exposure=ex;S.render.filepath=f'{OUT}/{var}-{s}.png';bpy.ops.render.render(write_still=True);print('DONE',var,s,flush=True)
