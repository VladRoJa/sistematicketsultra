const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const assert = require('node:assert/strict');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

(async () => {
  const root = path.resolve(__dirname, '../dist/frontend-angular');
  const server = http.createServer((req, res) => {
    const file = path.resolve(root, '.' + (req.url === '/' ? '/index.html' : req.url.split('?')[0]));
    if (!file.startsWith(root + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) return res.writeHead(404).end();
    res.setHeader('Content-Type', ({'.js':'text/javascript','.css':'text/css','.html':'text/html','.json':'application/json','.svg':'image/svg+xml'})[path.extname(file)] || 'application/octet-stream');
    fs.createReadStream(file).pipe(res);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  let browser;
  try {
    browser = await chromium.launch({headless:true, ...(process.env.PLAYWRIGHT_CHANNEL ? {channel:process.env.PLAYWRIGHT_CHANNEL} : {})});
    const page = await browser.newPage({viewport:{width:1440,height:900},acceptDownloads:true});
    const base = 'http://127.0.0.1:' + server.address().port;
    const user = {id:47,username:'qa_retention',rol:'ADMINISTRADOR',sucursal_id:1000,sucursales_ids:[1,2],department_id:7};
    const enc = v => Buffer.from(JSON.stringify(v)).toString('base64url');
    const token = enc({alg:'HS256'})+'.'+enc({sub:'47',rol:user.rol,exp:Math.floor(Date.now()/1000)+3600})+'.synthetic';
    await page.addInitScript(({token,user}) => {
      localStorage.setItem('token',token);
      localStorage.setItem('user',JSON.stringify(user));
      localStorage.setItem('suite.auth.lastRealActivityAt',String(Date.now()));
    },{token,user});
    const scope={role:'ADMINISTRADOR',is_global:true,allowed_branch_ids:[1,2],fixed_branch_id:null};
    const bucket=(key,label,count,total)=>({key,label,count,pct:Math.round(count*1000/total)/10});
    const summary={visits:100,unique_members:60,peak_occupancy:14,peak_business_date:'2026-11-30',peak_minute:540,average_duration_seconds:3600,median_duration_seconds:3600};
    const healthSummary={eligible_members:39067,members_with_visit:29941,members_without_visit:9126,utilization_pct:76.6,without_visit_pct:23.4,frequency_avg_per_week:2.1,frequency_median_per_week:2,members_14_plus_days_without_visit:10083,follow_up_members:9000,members_less_than_one_visit_per_week:5815};
    const monthly={date_from:'2026-11-01',date_to:'2026-11-30',distribution:[bucket('MONTHLY_VISITS_0','0 visitas',6314,33412),bucket('MONTHLY_VISITS_1_3','1 a 3 visitas',4162,33412),bucket('MONTHLY_VISITS_4_9','4 a 9 visitas',8808,33412),bucket('MONTHLY_VISITS_10_PLUS','10 o m\u00e1s visitas',14128,33412)]};
    const risks=[];
    const cohorts=[];
    const details=[];
    const healthRequests=[];
    const pendingRoutes=[];
    const pageErrors=[];
    const fixtureRow={id_socio:'SYNTHETIC-1',name:'Socio QA',branch_id:1,branch_name:'Club Uno QA',pin:'QA1',member_since:'2026-01-01',has_visit:false,visit_count:0,last_visit_date:'2026-10-30',days_since_last_visit:31,frequency_per_week:0,tariff:null,cohort_initial_visits:2,cohort_initial_last_visit:'2026-10-30'};
    page.on('pageerror',e=>pageErrors.push(e.message));
    await page.route('**/*',async route=>{
      const u=new URL(route.request().url());
      if(u.origin!==base) return route.abort();
      if(!u.pathname.startsWith('/api/')) return route.continue();
      const q=Object.fromEntries(u.searchParams);
      if(u.pathname==='/api/auth/session-info') return route.fulfill({json:{user}});
      if(u.pathname==='/api/sports-analysis/context') return route.fulfill({json:{allowed:true,user:{id:47,username:user.username,role:user.rol},scope}});
      if(u.pathname.endsWith('/attendance/catalogs')) return route.fulfill({json:{scope,branches:[{id:1,name:'Club Uno QA',track_label:'Uno',display_order:1,region_key:'qa',region_name:'QA'},{id:2,name:'Club Dos QA',track_label:'Dos',display_order:2,region_key:'qa',region_name:'QA'}],regions:[{key:'qa',name:'QA',branch_ids:[1,2]}],attendance_types:['SOCIO'],default_attendance_type:'SOCIO',latest_business_date:'2026-12-01'}});
      if(u.pathname.endsWith('/attendance/dashboard')) return route.fulfill({json:{scope,filters:{date_from:q.date_from,date_to:q.date_to,branch_id:null,region_key:null,attendance_type:'SOCIO'},summary,occupancy_profile:[],entries_by_hour:[],age_distribution:[],attendance_type_distribution:[],branch_ranking:[],data_quality:{closed:100,open:0,cross_day:0,invalid_time:0,unresolved_branch:0,non_operational_excluded:0}}});
      if(u.pathname.endsWith('/attendance/base-health')){
        if(q.retention_only==='1'){
          risks.push(q);
          return route.fulfill({json:{date_from:q.date_to==='2026-11-30'?'2026-11-01':'2026-11-02',date_to:q.date_to,min_absence_days:14,min_membership_days:30,distribution:[bucket('RETENTION_CANDIDATE','Candidatos a prevenci\u00f3n',1709,4162),bucket('RETENTION_OBSERVATION','En observaci\u00f3n',2453,4162)]}});
        }
        if(q.cohort==='1'){
          cohorts.push(q);
          const data={date_from:q.date_from,date_to:q.date_to,total:1458,detection_snapshot_date:q.date_from,evaluation_snapshot_date:q.date_to,visits_checked:179822,visits_resolved:178284,distribution:[bucket('COHORT_NO_RETURN','Sin retorno registrado',768,1458),bucket('COHORT_RETURN_LOW','Regresaron con 1 a 3 visitas',313,1458),bucket('COHORT_RETURN_4_PLUS','Regresaron con 4 o m\u00e1s visitas',120,1458),bucket('COHORT_OUTSIDE_BASE','Fuera de la base elegible al corte',257,1458)]};
          if(q.date_to==='2026-11-29'){pendingRoutes.push(()=>route.fulfill({json:data})); return;}
          return route.fulfill({json:data});
        }
        healthRequests.push(q);
        return route.fulfill({json:{scope,filters:{date_from:q.date_from,date_to:q.date_to,branch_id:q.branch_id?Number(q.branch_id):null,region_key:q.region_key||null,attendance_type:'SOCIO'},summary:healthSummary,monthly_visits:monthly,retention_risk:null,frequency_distribution:[bucket('ZERO','0 visitas',9126,39067),bucket('LT_1','Menos de 1 por semana',5815,39067)],recency_distribution:[bucket('DAYS_0_7','0-7 d\u00edas',23101,39067)],activation:{new_members:1705,distribution:[]},other_active_accesses:{count:0,tariff_distribution:[]},source:{available:true,snapshot_count:30,first_snapshot_date:'2026-11-01',last_snapshot_date:'2026-11-30',identity_coverage_pct:99,visits_checked:179822,visits_resolved:178284,effective_branch_ids:[1,2]}}});
      }
      if(u.pathname.endsWith('/attendance/base-health/members/export')){
        details.push({export:true,...q});
        return route.fulfill({contentType:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',body:Buffer.from('synthetic download')});
      }
      if(u.pathname.endsWith('/attendance/base-health/members')){
        details.push(q);
        return route.fulfill({json:{status:q.status,title:'Detalle QA',count:1,page:1,page_size:50,total_pages:1,rows:[fixtureRow]}});
      }
      return route.fulfill({status:403,json:{error:'synthetic unrelated endpoint disabled'}});
    });
    await page.goto(base+'/#/analisis-deportivo/aforo-asistencia',{waitUntil:'domcontentloaded'});
    const dashboard=page.locator('app-attendance-dashboard');
    await dashboard.getByRole('button',{name:'Salud de la base',exact:true}).waitFor({timeout:45000});
    await dashboard.getByRole('button',{name:'Salud de la base',exact:true}).click();
    await dashboard.getByRole('heading',{name:'Visitas en el mes'}).waitFor({timeout:30000});
    assert.equal(healthRequests.at(-1).include_retention,'0');
    assert.equal(await dashboard.getByRole('heading',{name:'Seguimiento de cohortes'}).count(),0);
    assert.equal(await dashboard.getByRole('heading',{name:'Detecci\u00f3n de candidatos'}).count(),0);
    const globalFrom=healthRequests.at(-1).date_from,globalTo=healthRequests.at(-1).date_to;
    const healthHeight=await page.evaluate(()=>document.documentElement.scrollHeight);
    const auditDir=process.env.RETENTION_QA_DIR;
    if(auditDir) await page.screenshot({path:path.join(auditDir,'retention-ui-health.png'),fullPage:true});
    await dashboard.getByRole('button',{name:'Retenci\u00f3n',exact:true}).click();
    await dashboard.getByRole('button',{name:/Candidatos a prevenci/}).waitFor();
    assert.equal(cohorts.length,0,'no automatic cohort query');
    assert.equal(await dashboard.getByRole('heading',{name:'Visitas en el mes'}).count(),0);
    const risk=dashboard.locator('.retention-panel').first();
    const follow=dashboard.locator('.retention-panel').nth(1);
    assert.equal(await dashboard.locator('app-suite-date-range-selector').count(),0);
    const date=risk.locator('input[type=date]');
    const start=follow.locator('input[type=date]').nth(0), end=follow.locator('input[type=date]').nth(1);
    assert((await date.boundingBox()).width<=240,'compact date');
    await date.fill('2026-11-30');
    await risk.getByRole('button',{name:'Consultar candidatos'}).click();
    await risk.getByRole('button',{name:/Candidatos a prevenci/}).waitFor();
    assert.equal(risks.at(-1).date_to,'2026-11-30');
    await start.fill('2026-11-30');
    await end.fill('2026-11-30');
    const run=follow.getByRole('button',{name:'Consultar seguimiento'});
    assert(await run.isDisabled());
    assert(await follow.getByText(/entre 1 y 30/).isVisible());
    await end.fill('2026-12-01');
    assert(await run.isEnabled());
    await run.click();
    await follow.getByRole('button',{name:/Sin retorno registrado/}).waitFor();
    assert.equal(cohorts.at(-1).date_from,'2026-11-30');
    assert.equal(cohorts.at(-1).date_to,'2026-12-01');
    assert.equal(risks.at(-1).date_to,'2026-11-30');
    await start.fill('2026-11-15');
    await end.fill('2026-11-29');
    await run.click();
    await page.waitForFunction(()=>document.body.innerText.includes('Consultando asistencias de la cohorte'));
    await end.fill('2026-11-30');
    await run.click();
    await follow.getByRole('button',{name:/Sin retorno registrado/}).waitFor();
    for(const release of pendingRoutes) await release().catch(()=>{});
    assert(await follow.getByText(/15\/11\/2026 al 30\/11\/2026/).isVisible());
    await follow.getByRole('button',{name:/Sin retorno registrado/}).click();
    const modal=page.getByRole('dialog');
    await modal.getByText('Socio QA',{exact:true}).waitFor();
    assert.equal(details.at(-1).date_from,'2026-11-15');
    assert.equal(details.at(-1).date_to,'2026-11-30');
    assert.equal(details.at(-1).status,'COHORT_NO_RETURN');
    const downloadPromise=page.waitForEvent('download');
    await modal.getByRole('button',{name:'Exportar Excel'}).click();
    const download=await downloadPromise;
    assert.equal(download.suggestedFilename(),'salud_base_cohort_no_return_2026-11-15_2026-11-30.xlsx');
    assert.equal(details.at(-1).export,true);
    await modal.getByRole('button',{name:'Cerrar',exact:true}).click();
    if(auditDir) await page.screenshot({path:path.join(auditDir,'retention-ui-followup.png'),fullPage:true});
    const retentionHeight=await page.evaluate(()=>document.documentElement.scrollHeight);
    await page.setViewportSize({width:390,height:844});
    const mobileInputs=await follow.locator('input[type=date]').evaluateAll(els=>els.map(e=>({w:e.getBoundingClientRect().width,x:e.getBoundingClientRect().x,right:e.getBoundingClientRect().right})));
    assert(mobileInputs.every(e=>e.w>0&&e.right<=390+1),'mobile date overflow');
    if(auditDir) await page.screenshot({path:path.join(auditDir,'retention-ui-mobile.png'),fullPage:true});
    await page.setViewportSize({width:1440,height:900});
    await dashboard.getByRole('button',{name:'Salud de la base',exact:true}).click();
    await dashboard.getByRole('heading',{name:'Visitas en el mes'}).waitFor();
    assert.equal(healthRequests.at(-1).date_from,globalFrom);
    assert.equal(healthRequests.at(-1).date_to,globalTo);
    await dashboard.getByRole('button',{name:'Retenci\u00f3n',exact:true}).click();
    await dashboard.getByRole('button',{name:/Candidatos a prevenci/}).waitFor();
    await dashboard.getByRole('combobox',{name:'Sucursal',exact:true}).click();
    await page.getByRole('option',{name:'Club Uno QA',exact:true}).click();
    assert.equal(await risk.getByRole('button',{name:/Candidatos a prevenci/}).count(),0);
    assert.equal(await follow.getByRole('button',{name:/Sin retorno registrado/}).count(),0);
    await risk.getByRole('button',{name:'Consultar candidatos'}).click();
    await risk.getByRole('button',{name:/Candidatos a prevenci/}).waitFor();
    assert.equal(risks.at(-1).branch_id,'1');
    await run.click();
    await follow.getByRole('button',{name:/Sin retorno registrado/}).waitFor();
    assert.equal(cohorts.at(-1).branch_id,'1');
    await follow.getByRole('button',{name:/Sin retorno registrado/}).click();
    await modal.getByText('Socio QA',{exact:true}).waitFor();
    assert.equal(details.at(-1).branch_id,'1');
    await modal.getByRole('button',{name:'Cerrar',exact:true}).click();
    assert.deepEqual(pageErrors,[]);
    console.log(JSON.stringify({result:'PASS',healthHeight,retentionHeight,mobileInputs,checks:'third view, independent dates, same-day invalid, future allowed through catalog, stale responses, modal/export request dates, mobile input width, global date isolation, branch scope invalidation and detail',riskRequests:risks.length,cohortRequests:cohorts.length}));
  } finally {
    await browser?.close();
    server.closeAllConnections();
    await new Promise(resolve=>server.close(resolve));
  }
})().catch(e=>{console.error(e);process.exitCode=1});
