"""End-to-end checks against the real database, using two throwaway accounts.

    docker compose exec app python ops/smoke_test.py

Cleanup is limited to those exact addresses. An earlier version matched
%@example.com and deleted an old account a previous test had given such an
address.
"""
import sys; sys.path.insert(0, "/app")
import re, logging, time
from sqlalchemy import text
from arxiver import app, db, magiclink
import arxiver.feed_index as fi
logging.disable(logging.INFO)
sent=[]; magiclink.mail=type('M',(),{'send':staticmethod(lambda *a,**k:sent.append(a))})()
fails=[]; n=0
def check(name,got,want=True):
    global n; n+=1
    if got!=want: fails.append(name); print('FAIL',name,'got',repr(got)[:120],'want',want)
def tok(html): return re.search(r'name="csrf_token"[^>]*value="([^"]+)"',html).group(1)
def signin(e):
    c=app.test_client(); c.post('/login',data={'email':e,'csrf_token':tok(c.get('/login').text)},headers={'CF-Connecting-IP':'test-'+e})
    c.get('/auth/verify?token='+re.search(r'token=(\S+)',sent[-1][2]).group(1)); return c
def sql(q,**p):
    with app.app_context():
        r=db.session.execute(text(q),p); r=r.fetchall() if r.returns_rows else None; db.session.commit(); return r
def truth(f):
    with app.app_context():
        q=fi._tsquery(f); db.session.execute(text("set local statement_timeout='60s'"))
        t={r[0] for r in db.session.execute(text("select article_id from articlesauthors where author_id in (select author_id from feedauthors where feed_id=:f) union select id from article where search_vector @@ to_tsquery(:q)"),{'f':f,'q':q})}
        g={r[0] for r in db.session.execute(text("select article_id from feed_article where feed_id=:f"),{'f':f})}
        return t==g,len(g)
try:
    an=app.test_client()
    for p,code in [('/',200),('/latest',200),('/latest/page/2',200),('/latest/page/100',200),('/latest/page/101',410),('/latest/page/0',404),('/page/306752',410),('/page/3',301),
        ('/search',200),('/search?q=qubit',200),('/search?q=qubit&page=2',200),('/search?q=x&page=999',410),('/search?q=x&page=-1',404),('/search?q=or',200),("/search?q=')%3B DROP",200),('/search?q=%5C',200),
        ('/search/transmon',301),('/search/advanced',301),('/article/2743389',200),('/article/999999999',404),('/article/abc',404),('/about',200),('/login',200),('/nope',404),
        ('/feed/3',302),('/feed/new',404),('/follow?author_id=5',302),('/autocomplete/author?q=sch',302),('/robots.txt',200),('/favicon.ico',200),('/manifest.webmanifest',200)]:
        check('anon GET '+p, an.get(p).status_code, code)
    check('anon follow POST', an.post('/follow/5').status_code, 302)
    for q in ['spin-orbit','quant-ph','fluxonium',"Shor's algorithm",'Schuster']:
        check('search finds '+q, 'class="paper"' in an.get('/search?q='+q).text)
    aid=sql("select id,arxiv_id from article where arxiv_id like '2510.%' limit 1")[0]
    for form in (aid[1],'arXiv:'+aid[1]+'v2'):
        check('arXiv id '+form, an.get('/search',query_string={'q':form}).headers.get('Location'),'/article/%d'%aid[0])
    a=signin('suite-a@test.invalid'); b=signin('suite-b@test.invalid')
    check('home with no feeds', 'New on arXiv' in a.get('/').text)
    r=a.post('/feed/new'); fid=int(re.search(r'/feed/(\d+)/edit',r.headers['Location']).group(1))
    page=a.get('/feed/%d/edit'%fid).text; check('edit page', 'Delete feed' in page)
    check('empty feed page','This feed is empty' in a.get('/feed/%d'%fid).text)
    check('home shows feed','This feed is empty' in a.get('/').text)
    check('add keyword', a.post('/feed/%d/add_keyword'%fid,json={'keyword':'fluxonium'}).status_code,200)
    check('index ok after kw', truth(fid)[0]); n1=truth(fid)[1]; check('kw nonempty', n1>50)
    check('add blank kw', a.post('/feed/%d/add_keyword'%fid,json={'keyword':' -- '}).status_code,400)
    a.post('/feed/%d/add_keyword'%fid,json={'keyword':'spin-orbit qubit'}); check('index ok 2 kws', truth(fid)[0])
    ds=sql("select a.id from author a join articlesauthors x on x.author_id=a.id where a.lastname='Schuster' group by a.id order by count(*) desc limit 1")[0][0]
    html=a.get('/follow?author_id=%d&feed_id=%d'%(ds,fid)).text; t=tok(html); check('follow form','Follow ' in html)
    check('follow', a.post('/follow/%d'%ds,data={'csrf_token':t,'feeds':fid,'authors':ds}).status_code,204)
    check('index ok after author', truth(fid)[0]); check('author added rows', truth(fid)[1]>n1)
    check('no csrf follow', a.post('/follow/%d'%ds,data={'feeds':fid,'authors':ds}).status_code,400)
    check('follow no feed', a.post('/follow/%d'%ds,data={'csrf_token':t,'authors':ds}).status_code,400)
    # cross-account
    tb=None; b.post('/feed/new'); hb=b.get('/follow?author_id=%d'%ds).text; tb=tok(hb)
    check('B follow into A feed', b.post('/follow/%d'%ds,data={'csrf_token':tb,'feeds':fid,'authors':ds}).status_code,400)
    for path,js in [('add_keyword',{'keyword':'x1'}),('remove_keyword',{'keyword':'fluxonium'}),('remove_author',{'author_id':ds})]:
        check('B '+path, b.post('/feed/%d/%s'%(fid,path),json=js).status_code,404)
    check('B edit', b.get('/feed/%d/edit'%fid).status_code,404)
    check('B delete', b.post('/feed/%d/delete'%fid,data={'csrf_token':tb}).status_code,404)
    check('B reads public', b.get('/feed/%d'%fid).status_code,200); check('B sees no Edit','Edit feed' not in b.get('/feed/%d'%fid).text)
    check('rename+private', a.post('/feed/%d/edit'%fid,data={'csrf_token':tok(a.get('/feed/%d/edit'%fid).text),'name':'<b>Mine'}).status_code,302)
    check('B private', b.get('/feed/%d'%fid).status_code,404); check('escaped','<b>Mine' not in a.get('/feed/%d'%fid).text)
    check('user page no email', 'suite-a@' not in b.get('/user/suite-a',follow_redirects=True).text)
    a.post('/feed/%d/remove_keyword'%fid,json={'keyword':'fluxonium'}); check('index ok after kw removal', truth(fid)[0])
    a.post('/feed/%d/remove_keyword'%fid,json={'keyword':'spin-orbit qubit'}); h=a.get('/feed/%d'%fid).text; check('every paper highlighted', h.count('class="paper"')<=h.count('class="followed"') and 'class="followed"' in h)
    a.post('/feed/%d/add_keyword'%fid,json={'keyword':'spin-orbit qubit'}); check('index ok re-add', truth(fid)[0])
    a.post('/feed/%d/remove_author'%fid,json={'author_id':ds}); check('index ok after author removal', truth(fid)[0])
    a.post('/feed/%d/remove_keyword'%fid,json={'keyword':'spin-orbit qubit'}); check('empty again', truth(fid),(True,0))
    check('follow by name', 'Follow ' in a.get('/follow',query_string={'name':'David Schuster'}).text)
    check('follow unknown','No author by that name' in a.get('/follow?name=zzqqxxyy').text)
    check('autocomplete', len(a.get('/autocomplete/author?q=Schust').json)>0); check('autocomplete \\', a.get('/autocomplete/author?q=a%5C').status_code,200)
    check('settings', a.get('/edit').status_code,200)
    check('related', 'Collaborators' in a.get('/author/%d/related'%ds).text); check('author page','Follow' in a.get('/author/%d'%ds).text)
    check('delete no csrf', a.post('/feed/%d/delete'%fid).status_code,400)
    check('delete', a.post('/feed/%d/delete'%fid,data={'csrf_token':tok(a.get('/feed/%d/edit'%fid).text)}).status_code,302)
    check('rows gone', sql('select count(*) from feed_article where feed_id=:f',f=fid)[0][0],0)
    # guard: a Referer, even our own host's, no longer lets a visitor in (057e4fd)
    g=app.test_client(); check('guard ignores referer', g.get('/author/%d'%ds,headers={'Referer':'https://localhost/x'}).status_code,302)
    check('guard none', app.test_client().get('/author/%d'%ds).status_code,302)
    m=re.search(r'src="(/js/arxiver.js\?v=\w+)"',an.get('/').text).group(1); check('immutable', 'immutable' in an.get(m).headers['Cache-Control'])
finally:
    sql("""delete from subscription where user_id in (select id from "user" where email like 'suite-%@test.invalid')""")
    for t in ('feedauthors','feedkeywords'): sql("delete from %s where feed_id in (select id from feed where owner_id in (select id from \"user\" where email like 'suite-%%@test.invalid'))"%t)
    sql("""delete from feed where owner_id in (select id from "user" where email like 'suite-%@test.invalid')""")
    sql("""delete from "user" where email like 'suite-%@test.invalid'"""); sql("delete from auth_token where email like 'suite-%@test.invalid'")
    sql("delete from keyword k where keyword in ('spin-orbit qubit','fluxonium') and not exists (select 1 from feedkeywords f where f.keyword_id=k.id)")
print('%d checks, %d failed'%(n,len(fails)), '| users',sql('select count(*) from "user"')[0][0],'feeds',sql('select count(*) from feed')[0][0])
