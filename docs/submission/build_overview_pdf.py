# Builds the two-page GDSC 2026 solution overview PDF.
# Ideas and structure: docs/wiki/solution-overview-pdf.md
# Run from this folder:
#   uv run --with reportlab==4.2.5 --with pillow==11.0.0 python build_overview_pdf.py
# Uses macOS system fonts (DIN Condensed, Georgia, Arial) with Windows fallbacks.
import os
os.chdir(os.path.dirname(os.path.abspath(__file__)))
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics as fm
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from PIL import Image

FONT_CANDIDATES = {
 'D': [
  '/System/Library/Fonts/Supplemental/DIN Condensed Bold.ttf',
  'C:/Windows/Fonts/framd.ttf',
  'C:/Windows/Fonts/bahnschrift.ttf',
 ],
 'G': [
  '/System/Library/Fonts/Supplemental/Georgia.ttf',
  'C:/Windows/Fonts/georgia.ttf',
 ],
 'B': [
  '/System/Library/Fonts/Supplemental/Arial Bold.ttf',
  'C:/Windows/Fonts/arialbd.ttf',
 ],
 'R': [
  '/System/Library/Fonts/Supplemental/Arial.ttf',
  'C:/Windows/Fonts/arial.ttf',
 ],
}
for code, paths in FONT_CANDIDATES.items():
 path = next((p for p in paths if os.path.exists(p)), None)
 if not path:
  raise FileNotFoundError(f'Missing font for {code}: {paths}')
 fm.registerFont(TTFont(code, path))

W,H=A4
c=Canvas('ocean_protection_gaps_team_TestTeamDoNotMind_solution.pdf',pagesize=A4)
c.setTitle('Ocean Protection Gaps | GDSC 2026 solution overview');c.setAuthor('Ocean Protection Gaps')
K='#080f12';T='#006e70';M='#41565b';A='#70ead0';F='#ffffff';L='#B3C9C8'
def box(x,t,w,h,col=K):
 c.setFillColor(HexColor(col));c.rect(x,H-t-h,w,h,fill=1,stroke=0)
def tx(x,y,s,font='G',z=11,col=K):
 c.setFont(font,z);c.setFillColor(HexColor(col));c.drawString(x,H-y,s)
 return fm.stringWidth(s,font,z)
def tx_fit(x,y,s,font,z,max_w,col=K):
 while fm.stringWidth(s,font,z)>max_w and z>8:
  z-=0.5
 return tx(x,y,s,font,z,col)
def para(x,y,s,w=510,z=11,dy=16,font='G',col=K,lead=None):
 # lead: (text, font, colour) drawn inline before the paragraph
 line='';x0=x
 if lead:
  lw=tx(x,y,lead[0],lead[1],z,lead[2])+5;x=x0+lw;w0=w-lw
 else:w0=w
 for word in s.split():
  if fm.stringWidth((line+' '+word).strip(),font,z)>w0:
   tx(x,y,line,font,z,col);line='';y+=dy;x=x0;w0=w
  line=(line+' '+word).strip()
 tx(x,y,line,font,z,col);return y
def pic(path,x,y,w,crop=None,shift=0):
 a=Image.open(path);h=w*a.height/a.width
 if crop:
  c.saveState();p=c.beginPath();p.rect(x,H-y-crop,w,crop);c.clipPath(p,stroke=0)
 c.drawImage(path,x,H-y-h+(h-crop)*shift if crop else H-y-h,w,h)
 if crop:c.restoreState()
def link(x,y,label,path,col=T):
 w=tx(x,y,label,'B',10,col);box(x,y+3,w,.7,col);c.linkURL('https://d31hwvaa0dwkwk.cloudfront.net/'+path,(x,H-y-5,x+w,H-y+12))
 return w
def rlink(y,label,path,col=T):
 w=fm.stringWidth(label,'B',10);link(555-w,y,label,path,col)
def foot(n):
 box(40,794,515,.7);tx(40,815,'GDSC 2026     /     DECODE THE DEEP                                    OCEAN PROTECTION GAPS','B',8);tx(530,815,str(n)+'  /  2','B',8)

# ---------------- PAGE 1: THE FOUNDATION ----------------
pic('shark.png',0,0,W,240)
tx(40,32,'GDSC 2026    /    SOLUTION OVERVIEW','B',9,F)
box(0,98,224,124,K)
hz=42
while fm.stringWidth('PROTECTION','D',hz)>172 and hz>20:hz-=0.5
tx(39,140,'OCEAN','D',hz,F)
tx(39,177,'PROTECTION','D',hz,F)
tx(39,214,'GAPS','D',hz,A)
tx_fit(40,278,'BUILT FOR 30×30. EVERY REQUIREMENT MET.','D',35,515)
print('intro',para(40,300,'Ocean Protection Gaps answers every question in the challenge brief, showing where protection misses vital wildlife habitats and by how much. Beyond mapping the gaps, it equips WWF teams to prioritize action and defend the case for 30×30.',515,11.2,15.2))
tx_fit(40,362,'HOW WE ADDRESSED WWF’S SIX ADDITIONAL PRIORITIES','D',21,515)
for i,(topic,body) in enumerate([
('Present the map','Save curated map stories, present them full-screen to boards or partners, and share live links so colleagues can explore the exact same view.'),
('Track progress','Trace how ocean protection has grown since 2000 and compare the recent pace against what is needed to reach 30% by 2030.'),
('Compare countries','Benchmark neighbouring waters side by side, measure the area still needed for 30%, and pinpoint whether fishing, habitat gaps, or governance lag.'),
('Defend a figure','Trace any figure straight to its method, coverage, and limits. Every export carries a ready-to-use citation tied to the underlying data release.'),
('Work with AI','Inspect the data behind every answer, undo map changes, and keep drafts safe—or connect WWF’s own assistant so internal documents stay private.'),
('Reach partners','Work seamlessly in English or French across the map, assistant, country summaries, exports, and plain-language data caveats.')]):
 y=388+30.5*i
 box(40,y-13,515,.48,L)
 tx(40,y,topic,'B',10.2,T)
 if para(174,y,body,381,9.5,11.8,'R')>y+12:print('wrap',topic)
# data expansion band
bt=572;box(40,bt,515,172,K)
tx_fit(54,bt+54,'7 TO 21','D',36,92,A)
tx(54,bt+72,'DATA SOURCES','B',9.2,F)
box(54,bt+88,78,.5,'#2c4045')
tx_fit(54,bt+124,'25','D',32,92,A)
tx(54,bt+142,'DATASETS','B',9.2,F)
R0=158;R1=238
tx_fit(R0,bt+26,'WE TRIPLED THE NUMBER OF DATA SOURCES','D',19.5,387,F)
print('band',para(R0,bt+42,'So WWF can see what lives in a gap, who uses it, and whether rules hold.',385,9.6,12.2,'R','#cfe3e0'))
for i,(dim,body) in enumerate([
('Biodiversity','Species records, threatened wildlife, coral reefs, and 269 bioregions'),
('Deep ocean','9,951 seamounts, 721 hydrothermal vents, and seabed mining contracts'),
('Human activity','Shipping density, ports, and satellite-detected dark fishing vessels'),
('Governance','Rule of law, illegal fishing risk, and national governance bands'),
('Socioeconomic','Ocean health, fisheries production, and coastal economic indicators')]):
 y=bt+68+20*i
 box(R0,y-12,387,.4,'#2c4045')
 tx(R0,y+2,dim,'B',9.1,A)
 if para(R1,y+2,body,307,8.9,11,'R',F)>y+2:print('wrap',dim)
link(40,765,'Inspect sources and licences','data')
tx(40,782,'7 challenge sources + 13 analytical sources + 1 maritime boundary reference.  Data release 2026-12-15.2.  Shark illustration generated with AI.','R',7.6,M)
foot(1);c.showPage()

# ---------------- PAGE 2: THE INNOVATION ----------------
tx(40,38,'BEYOND THE BRIEF     /     WHAT WWF CAN BUILD ON','B',9,T)
tx_fit(40,82,'FIVE CAPABILITIES BEYOND THE BRIEF','D',34,515)
def icon(i,x,y,r=18.5):
 c.saveState();c.translate(x,H-y);c.setLineWidth(1.45);c.setLineCap(1);c.setLineJoin(1)
 c.setFillColor(HexColor(T));c.circle(0,0,r,fill=1,stroke=0);c.setStrokeColor(HexColor(F))
 def path(*a):
  p=c.beginPath();p.moveTo(*a[0])
  for xy in a[1:]:p.lineTo(*xy)
  c.drawPath(p)
 if i==0:   # plan: bars
  for x,h in [(-8,7),(0,13),(8,19)]:c.rect(x-2,-9,4,h)
 elif i==1: # research: speech bubble with tick
  path((-10,10),(10,10),(10,-5),(0,-5),(-6,-11),(-6,-5),(-10,-5),(-10,10))
  path((-5,3),(-1,0),(5,6))
 elif i==2: # connect: linked nodes
  for p_ in [(-8,-6),(8,-6),(0,8)]:c.circle(*p_,3.6)
  c.line(-5,-6,5,-6);c.line(-6,-3,-2,5);c.line(6,-3,2,5)
 c.restoreState()
big=[
('PLAN','A conservation decision-support system','Plan 30×30','plan',
 'Screen unprotected sites across wildlife value, human use, and governance with four strategies or custom weights. Shortlist sites to see how far they move a country towards 30%.',
 'Trade-offs stay in the open. Sites ranking high under every strategy stand out, separating robust priorities from assumption-driven ones. Rankings screen; teams decide.'),
('RESEARCH','Crowdsourced research with independent checks','Research Desk','research',
 'Global maps miss local fishery disputes and draft plans. Turn any site into an open question anyone can investigate—with figures checked against the release and quotes sourced.',
 'Crowdsource local knowledge across WWF offices, partners, and independent researchers. Findings stay research leads until a second team confirms them.'),
('CONNECT','Run your own analysis with WWF’s AI agents','Connect an agent via MCP','evidence/join.txt',
 'Connect your own AI assistant or agent via MCP to access every dataset and tool directly. Run custom analyses alongside internal documents, and share findings back if you like.',
 'All underlying data is open and easy to work with inside WWF’s own workflows. Any findings an agent shares pass the same independent checks as human work.')]
y=124
for i,(name,tag,label,url,built,why) in enumerate(big):
 icon(i,60,y+11)
 w=tx(92,y+7,name,'D',21)
 tx(92+w+10,y+7,tag,'B',10.2,T)
 rlink(y+6,label,url)
 y=para(92,y+24,built,463,10.1,13.4)
 y=para(92,y+15,why,463,10.1,13.4,'G',K,('For WWF:','B',T))
 if i<2:box(92,y+12,463,.48,L)
 y+=28
print('after big',y)
# small cards: engage + extend (matching 62 pt visual header on both)
ct=y+4;cw=252;ch=172
box(40,ct,cw,ch,'#eef5f4');box(303,ct,cw,ch,'#eef5f4')
pic('fiji-small.png',40,ct,cw,62,shift=.75)
tx(52,ct+82,'ENGAGE','D',18);tx(52,ct+96,'Learning with real data','B',9.3,T)
print('engage',para(52,ct+112,'Ocean Case Files turns real ocean data into four playable cases—draw a marine park and weigh wildlife against fishing—paired with illustrated field briefs.',cw-24,9.2,12.2,'G'))
link(52,ct+159,'Play Ocean Case Files','play')
# matching dark-ocean technical strip for EXTEND
box(303,ct,cw,62,K)
pills=[('REST API','OpenAPI'), ('MCP SERVER','AI tools'), ('GIS / STAC','PMTiles & GeoJSON'), ('RELEASES','Versioned & cited')]
pw=110;ph=21;px0=314;py0=ct+8
for idx,(p_title,p_sub) in enumerate(pills):
 px=px0+(idx%2)*(pw+10);py=py0+(idx//2)*(ph+6)
 box(px,py,pw,ph,'#14262b')
 tx(px+6,py+9.5,p_title,'B',7.3,A)
 tx(px+6,py+17.5,p_sub,'R',6.8,'#cfe3e0')
tx(315,ct+82,'EXTEND','D',18);tx(315,ct+96,'An open platform WWF can build on','B',9.3,T)
print('extend',para(315,ct+112,'Embed the same analytical engine in WWF’s own tools via open APIs and GIS layers. Every export cites its release so figures stay reproducible.',cw-24,9.2,12.2,'G'))
link(315,ct+159,'Data and methods','methods')
# closing band
bt=ct+ch+14;box(40,bt,515,758-bt,K)
tx_fit(54,bt+26,'ONE ANALYTICAL FOUNDATION. MANY WAYS TO USE IT.','D',20,487,A)
print('close',para(54,bt+44,'A researcher on the map, a policymaker reading a brief, a student solving a case, and an AI agent checking a gap all work from the same evidence—ready for WWF to adopt and build on.',487,10.2,13.4,'G',F),bt)
users=[('RESEARCHER','explores the map'),('POLICYMAKER','reads a country brief'),('STUDENT','plays a case'),('AI AGENT','checks a gap via MCP')]
bw=113;gx=(487-4*bw)/3
for i,(u,d) in enumerate(users):
 x=54+i*(bw+gx)
 box(x,bt+69,bw,34,'#14262b')
 tx(x+8,bt+83,u,'D',12,A);tx(x+8,bt+96,d,'R',8.1,F)
 box(x+bw/2-.5,bt+103,1,9,'#80bcb8')
box(54,bt+112,487,18,T)
lab='SAME EVIDENCE   /   ONE VERSIONED DATA RELEASE'
tx(54+(487-fm.stringWidth(lab,'B',8.5))/2,bt+124,lab,'B',8.5,F)
lw=link(40,776,'Open Ocean Protection Gaps','')
tx(40+lw+10,776,'d31hwvaa0dwkwk.cloudfront.net','R',8.5,M)
vid='Full workflow shown in the submission video'
tx(555-fm.stringWidth(vid,'R',8.5),776,vid,'R',8.5,M)
foot(2);c.save()
