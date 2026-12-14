import json,sys
BLUE="#012169";RED="#C8102E"
races=[
 ("sfl-r08-long-beach","OPEN WHEEL · SUPER FORMULA LIGHTS","SFL SEASON 3 · ROUND 8 OF 16","Long Beach","Street Circuit","WEDNESDAY","DEC 16",None),
 ("sfl-r09-miami","OPEN WHEEL · SUPER FORMULA LIGHTS","SFL SEASON 3 · ROUND 9 OF 16","Miami","Grand Prix","WEDNESDAY","DEC 23",None),
 ("sfl-r10-nurburgring","OPEN WHEEL · SUPER FORMULA LIGHTS","SFL SEASON 3 · ROUND 10 OF 16","Nürburgring","Grand-Prix-Strecke","WEDNESDAY","DEC 30",None),
 ("sfl-r11-mugello","OPEN WHEEL · SUPER FORMULA LIGHTS","SFL SEASON 3 · ROUND 11 OF 16","Mugello","Grand Prix","THURSDAY","JAN 7",None),
 ("sfl-r12-road-atlanta","OPEN WHEEL · SUPER FORMULA LIGHTS","SFL SEASON 3 · ROUND 12 OF 16","Road Atlanta","Full Circuit","THURSDAY","JAN 14",None),
 ("pc-fall26-paul-ricard","PISTON CUP · FALL 26","PISTON CUP FALL 26 · ROUND 11 OF 13","Paul Ricard","East · Full Chicane · Caterham 420R","SATURDAY","DEC 19","caterham-420r-cutout.png"),
 ("pc-fall26-lime-rock","PISTON CUP · FALL 26","PISTON CUP FALL 26 · ROUND 12 OF 13","Lime Rock","Grand Prix · Caterham 420R","SATURDAY","DEC 26","caterham-420r-cutout.png"),
 ("pc-fall26-miami","PISTON CUP · FALL 26","SEASON FINALE · ROUND 13 OF 13","Miami","Grand Prix · GT3","SATURDAY","JAN 2",None),
]
CHK="repeating-conic-gradient(#fff 0 25%, #0b0f1a 0 50%) 0 0/44px 44px"
def page(r):
    slug,band,kick,trk,lay,day,date,car=r
    carimg=f'<img src="{car}" style="position:absolute;right:-40px;bottom:150px;width:820px">' if car else ''
    size=230 if len(trk)<=9 else 190
    return f'''<!doctype html><html><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@600;700;800&family=Inter:wght@500;700&display=swap" rel="stylesheet">
<style>body{{margin:0}}*{{box-sizing:border-box}}.bc{{font-family:'Barlow Condensed',sans-serif}}</style></head><body>
<div style="width:1920px;height:1080px;position:relative;overflow:hidden;background:#F4F6FA;color:{BLUE};font-family:Inter,sans-serif">
<div style="position:absolute;left:0;top:0;bottom:0;width:150px;background:{CHK}"></div>
<div style="position:absolute;left:150px;top:0;bottom:0;width:22px;background:{RED}"></div>
{carimg}
<div style="position:absolute;left:250px;top:90px;right:80px">
<div class="bc" style="font-weight:700;font-size:52px;letter-spacing:.16em;color:{RED}">{kick}</div>
<div class="bc" style="font-weight:800;font-size:{size}px;line-height:.88;text-transform:uppercase;margin-top:18px">{trk}</div>
<div class="bc" style="font-weight:600;font-size:54px;letter-spacing:.04em;color:#24345A;text-transform:uppercase;margin-top:18px">{lay}</div>
<div style="display:flex;gap:70px;align-items:flex-start;margin-top:54px">
<div><div class="bc" style="font-weight:700;font-size:38px;letter-spacing:.16em;color:#3E4C6B">{day}</div>
<div class="bc" style="font-weight:800;font-size:130px;line-height:1;color:{RED}">{date}</div></div>
<div><div class="bc" style="font-weight:700;font-size:38px;letter-spacing:.16em;color:#3E4C6B">LIVE AT</div>
<div class="bc" style="font-weight:800;font-size:130px;line-height:1;color:{RED}">8 PM ET</div><div style="font-size:34px;font-weight:500;color:#24345A;margin-top:10px">7 CT · 6 MT · 5 PT</div></div>
</div></div>
<div style="position:absolute;left:172px;right:0;bottom:0;height:150px;background:{BLUE};display:flex;align-items:center;gap:40px;padding:0 70px;color:#fff">
<img src="rw-logo-white.png" style="height:78px">
<div class="bc" style="font-weight:700;font-size:54px;letter-spacing:.12em">{band}</div>
<div class="bc" style="margin-left:auto;font-weight:700;font-size:44px;letter-spacing:.1em;color:#fff;background:{RED};padding:8px 26px">LIVE</div>
</div></div></body></html>'''
for r in races: open(r[0]+".html","w").write(page(r))
json.dump([r[0] for r in races],open("list.json","w"))
