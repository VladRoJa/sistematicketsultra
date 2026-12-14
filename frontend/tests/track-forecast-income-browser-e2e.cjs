// Browser smoke test of actual compiled Angular with synthetic API only.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
(async()=>{
 const root=path.resolve(process.env.FORECAST_QA_DIST || path.join(__dirname,'../dist/frontend-angular'));
 assert(fs.existsSync(path.join(root,'index.html')), 'Angular build required');
 const server=http.createServer((req,res)=>{
   const file=path.resolve(root,'.'+(req.url==='/'?'/index.html':req.url.split('?')[0]));
   if(!file.startsWith(root+path.sep)||!fs.existsSync(file)||!fs.statSync(file).isFile())return res.writeHead(404).end();
   res.setHeader('Content-Type',({'.js':'text/javascript','.html':'text/html','.css':'text/css','.json':'application/json','.svg':'image/svg+xml'})[path.extname(file)]||'application/octet-stream');
   fs.createReadStream(file).pipe(res);
 });
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 let browser;
 try {
  browser=await chromium.launch({headless:true});
  const page=await browser.newPage({viewport:{width:1440,height:900}});
  const base='http://127.0.0.1:'+server.address().port;
  const user={id:47,username:'qa_forecast',rol:'ADMINISTRADOR',sucursal_id:1000,sucursales_ids:[1,2],department_id:7};
  const enc=v=>Buffer.from(JSON.stringify(v)).toString('base64url');
  const token=enc({alg:'HS256'})+'.'+enc({sub:'47',rol:user.rol,exp:Math.floor(Date.now()/1000)+3600})+'.synthetic';
  await page.addInitScript(({token,user})=>{
    localStorage.setItem('token',token);
    localStorage.setItem('user',JSON.stringify(user));
    localStorage.setItem('suite.auth.lastRealActivityAt',String(Date.now()));
  },{token,user});
  const access={type:'global',is_global:true,authorized_branch_ids:[1,2],authorized_branch_count:2,fallback_used:false,fallback_reason:null};
  const catalogs={status:'ok',context:{user_access_scope:access,default_scope:'national',default_scope_id:null,default_cohort:'all',default_generation_mode:'manual_preview'},capabilities:{can_view_national:true},scopes:[{key:'national',label:'Nacional'}],cohorts:[{key:'all',label:'Total Ultra'}],regions:[],branches:[{sucursal_canon:'A',sucursal_id:1,label:'Club A'},{sucursal_canon:'B',sucursal_id:2,label:'Club B'}],generation_modes:['manual_preview','official_closed_day']};
  const cov=(included)=>({status:included===2?'available':included===1?'partial':'unavailable',eligible_branch_count:2,included_branch_count:included,excluded_branch_count:2-included});
  const fixture=(day,partial)=>{
    const close=partial?null:900000;
    const summary={branch_count:2,goal_month:null,real_mtd:350000,real_mtd_comparable_to_goal:null,real_mtd_comparable_to_pace:null,goal_expected_mtd_at_cutoff:null,gap_vs_goal_pace:null,gap_vs_goal_pace_pct:null,projected_close:close,projected_close_covered_subtotal:partial?500000:900000,projected_close_comparable_to_goal:null,goal_month_comparable_to_projection:null,real_mtd_comparable_to_projection:null,projected_gap_to_goal:null,projected_goal_attainment_pct:null,remaining_to_goal:null,remaining_days:20,required_daily_average:null};
    summary.metric_coverage=Object.fromEntries(Object.keys(summary).filter(k=>!['branch_count','remaining_days','projected_close_covered_subtotal'].includes(k)).map(k=>[k,cov(k==='projected_close'?(partial?1:2):k==='real_mtd'?2:0)]));
    const series=Object.fromEntries(['actual','required','projected','pace_actual','projection_actual','projection_required'].map(k=>[k,{status:'unavailable',points:[]}]));
    const methods=Object.fromEntries([['branch_historical_calendar_weights',partial?1:2],['linear_mtd_pace',0],['legacy_21_calendar_weights',0],['unavailable',partial?1:0]].map(([k,n])=>[k,{branch_count:n,projected_branch_count:k==='unavailable'?0:n}]));
    return {status:'ok',context:{requested_track_date:day,resolved_track_date:day,target_month:'2026-12-01',generation_mode:'manual_preview',scope:'national',scope_id:null,cohort:'all',user_access_scope:access,resolved_version:{id:1,version_type:'preview_operativo',status:'success',generated_at_utc:day+'T18:00:00Z'}},summary,series,breakdown:{dimension:'cohort',items:[]},quality:{status:'partial',provider_max_lag_days:day==='2026-12-14'?3:null,methodology:{forecast_policy:day==='2026-12-11'?'remaining-median-3m-v1':'december-national-pace-v1'},branches:{selected:2,included:2,with_goal:0,with_projection:partial?1:2,without_region:0},projection_methods:methods,legacy_21_curve:{contributing_branch_count:0}}};
  };
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',async route=>{
    const u=new URL(route.request().url());
    if(u.origin!==base)return route.abort();
    if(!u.pathname.startsWith('/api/'))return route.continue();
    if(u.pathname==='/api/auth/session-info')return route.fulfill({json:{user}});
    if(u.pathname==='/api/track/forecast/center/catalogs')return route.fulfill({json:catalogs});
    if(u.pathname==='/api/track/forecast/center'){
      const day=u.searchParams.get('track_date');
      return route.fulfill({json:fixture(day,day==='2026-12-12')});
    }
    return route.fulfill({status:403,json:{error:'synthetic unrelated endpoint disabled'}});
  });
  await page.goto(base+'/#/warehouse/track/forecast-center?track_date=2026-12-11&generation_mode=manual_preview&scope=national&cohort=all&breakdown=cohort&view=summary',{waitUntil:'domcontentloaded'});
  const panel=page.locator('app-track-forecast-center-summary');
  await panel.waitFor({timeout:45000});
  const explanationButton=page.getByRole('button',{name:/C\u00f3mo se calcula el Forecast/});
  await explanationButton.click();
  const explanation=page.getByRole('dialog');
  await explanation.waitFor();
  assert.match(await explanation.innerText(),/Wellhub y TotalPass/);
  assert.match(await explanation.innerText(),/310,000/);
  assert.match(await explanation.innerText(),/tres meses completos anteriores/);
  assert.match(await explanation.innerText(),/La meta cambia el Forecast/);
  await explanation.getByRole('button',{name:'Cerrar'}).click();
  await explanation.waitFor({state:'hidden'});
  assert.equal(await explanationButton.evaluate(el=>document.activeElement===el),true);
  console.log('PASS: forecast explanation opens, explains rules, closes and restores focus.');

  const projection=panel.locator('.metric').filter({hasText:/2 de 2 sucursales con proyecci/});
  await projection.waitFor();
  assert.match(await projection.locator('strong').innerText(),/900,000/);
  assert.match(await panel.locator('.summary-view__message').innerText(),/900,000/);
  await page.locator('app-track-forecast-center input[type=date]').fill('2026-12-12');
  await page.getByText(/Subtotal cubierto/).waitFor({timeout:30000});
  await explanationButton.click();
  await explanation.waitFor();
  assert.match(await explanation.innerText(),/dos diciembres anteriores/);
  assert.match(await explanation.innerText(),/De enero a noviembre/);
  await explanation.getByRole('button',{name:'Cerrar'}).click();
  await explanation.waitFor({state:'hidden'});
  const partialCard=panel.locator('.metric').filter({hasText:/Subtotal cubierto/});
  assert.match(await partialCard.innerText(),/500,000/);
  assert.doesNotMatch(await partialCard.locator('strong').innerText(),/500,000/);
  assert.match(await panel.locator('.summary-view__message').innerText(),/No hay una proyecci/);
  await page.locator('app-track-forecast-center input[type=date]').fill('2026-12-14');
  const staleCard=panel.locator('.metric').filter({hasText:/Agregadoras con atraso de hasta 3 d/});
  await staleCard.waitFor({timeout:30000});
  assert.match(await staleCard.locator('strong').innerText(),/900,000/);
  assert.match(await panel.locator('.summary-view__message').innerText(),/900,000/);
  assert.deepEqual(errors,[]);
  console.log('PASS: no-goal forecast shown; incomplete coverage shows subtotal without publishing it as full close; no browser exceptions.');
 } finally {await browser?.close(); await new Promise(r=>server.close(r));}
})().catch(e=>{console.error(e);process.exitCode=1;});
