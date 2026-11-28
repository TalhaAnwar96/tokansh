import test from 'node:test';
import assert from 'node:assert/strict';
import {chartBuckets,filterFunded,interestReceived,lenderMetrics,principalRecovered} from '../src/api/lenderPortfolio.ts';

const base=(id,state)=>({
 id,borrower_id:'00000000-0000-4000-8000-000000000003',property_id:'f6169750-4676-4e99-887f-2bc5471bd518',asset_class:'ANSH',quantity:10,
 unit_value_minor:'100000',ltv_percent:60,annual_rate_bps:1200,term_months:12,lender_id:'axim-bank',type:'SIMULATED_FINANCING',simulated:true,on_chain_lock:false,reservation_active:state==='DISBURSED',
 collateral_value_minor:'1000000',principal_minor:'600000',interest_minor:'72000',repayment_minor:'672000',outstanding_principal_minor:state==='DISBURSED'?'600000':'0',amount_due_minor:state==='DISBURSED'?'672000':'0',
 created_at:'2026-11-20T10:00:00Z',updated_at:'2026-11-23T10:00:00Z',assessment:null,
 timeline:[
  {state:'APPLIED',timestamp:'2026-11-20T10:00:00Z',actor_role:'INVESTOR',simulated:true},
  {state:'APPROVED',timestamp:'2026-11-21T10:00:00Z',actor_role:'LENDER',simulated:true},
  ...(state==='DISBURSED'?[{state:'DISBURSED',timestamp:'2026-11-22T10:00:00Z',actor_role:'LENDER',simulated:true}]:[]),
  ...(state==='REPAID'?[{state:'DISBURSED',timestamp:'2026-11-22T10:00:00Z',actor_role:'LENDER',simulated:true},{state:'REPAID',timestamp:'2026-11-23T10:00:00Z',actor_role:'INVESTOR',simulated:true}]:[])
 ]
});

test('lender metrics separate current balances from period activity and keep principal exact',()=>{
 const active=base('70000000-0000-4000-8000-000000000001','DISBURSED');
 const closed=base('70000000-0000-4000-8000-000000000002','REPAID');
 const result=lenderMetrics([active,closed],Date.parse('2026-11-24T00:00:00Z'));
 assert.equal(result.outstanding,'600000');
 assert.equal(result.totalDisbursed,'1200000');
 assert.equal(result.recovered,'600000');
 assert.equal(result.periodRepayments,'672000');
 assert.equal(result.periodInterest,'72000');
 assert.equal(result.activeCollateral,'1000000');
});

test('funded loan filters exclude pending facilities and classify active versus closed',()=>{
 const active=base('70000000-0000-4000-8000-000000000003','DISBURSED');
 const closed=base('70000000-0000-4000-8000-000000000004','REPAID');
 const pending=base('70000000-0000-4000-8000-000000000005','APPROVED');
 const properties={'f6169750-4676-4e99-887f-2bc5471bd518':{name:'Silver Oak',location:'Pune',ansh_symbol:'ANSH-OAK'}};
 assert.deepEqual(filterFunded([active,closed,pending],'ALL','oak',properties).map(loan=>loan.id),[active.id,closed.id]);
 assert.deepEqual(filterFunded([active,closed,pending],'ACTIVE','',properties).map(loan=>loan.id),[active.id]);
 assert.deepEqual(filterFunded([active,closed,pending],'CLOSED','',properties).map(loan=>loan.id),[closed.id]);
});

test('portfolio chart buckets only confirmed lifecycle events',()=>{
 const active=base('70000000-0000-4000-8000-000000000006','DISBURSED');
 const pending=base('70000000-0000-4000-8000-000000000007','APPROVED');
 const buckets=chartBuckets([active,pending],'DISBURSED',null,'ALL');
 assert.equal(buckets.length,1);
 assert.equal(buckets[0].value,'600000');
 assert.deepEqual(chartBuckets([pending],'REPAID',null,'ALL'),[]);
});

test('closed recovery and interest derive from recorded repayment fields',()=>{
 const closed=base('70000000-0000-4000-8000-000000000008','RELEASED');
 closed.timeline=[...closed.timeline,{state:'REPAID',timestamp:'2026-11-23T10:00:00Z',actor_role:'INVESTOR',simulated:true}];
 assert.equal(principalRecovered([closed]),'600000');
 assert.equal(interestReceived([closed]),'72000');
});
