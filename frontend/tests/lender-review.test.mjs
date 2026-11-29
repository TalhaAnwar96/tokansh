import test from 'node:test';
import assert from 'node:assert/strict';
import {financeQuote,parseLoan} from '../src/api/financing.ts';
import {filterReviewApplications,operationalReviewCounts,resolveSelectedApplicationId,retainSelectedApplicationId,reviewAction,reviewCategory} from '../src/api/lenderReview.ts';
import {loanActions} from '../src/app/workspace.ts';

function loan(state,id,updated_at){
 return parseLoan({type:'SIMULATED_FINANCING',id,borrower_id:'00000000-0000-4000-8000-000000000003',borrower_name:'Aarav',lender_name:'Axim Bank',property_id:'f6169750-4676-4e99-887f-2bc5471bd518',asset_class:'ANSH',quantity:1,unit_value_minor:'1000000',ltv_percent:60,annual_rate_bps:1000,term_months:12,...financeQuote(1,'1000000',60,1000,12),state,reservation_active:['APPROVED','DISBURSED','REPAID'].includes(state),simulated:true,on_chain_lock:false,outstanding_principal_minor:state==='DISBURSED'?'600000':'0',amount_due_minor:state==='DISBURSED'?'660000':'0',created_at:updated_at,updated_at,assessment:null,timeline:[{state,timestamp:updated_at,actor_role:'LENDER',simulated:true}]});
}

test('application review categorizes only actionable current statuses',()=>{
 const loans=[loan('APPLIED','70000000-0000-4000-8000-000000000001','2026-11-28T00:00:00Z'),loan('ASSESSED','70000000-0000-4000-8000-000000000002','2026-11-28T01:00:00Z'),loan('APPROVED','70000000-0000-4000-8000-000000000003','2026-11-28T02:00:00Z'),loan('DISBURSED','70000000-0000-4000-8000-000000000004','2026-11-28T03:00:00Z'),loan('REJECTED','70000000-0000-4000-8000-000000000005','2026-11-28T04:00:00Z')];
 assert.deepEqual(operationalReviewCounts(loans),{all:3,pending:2,approved:1});
 assert.equal(reviewCategory('RELEASED'),null);
 assert.equal(reviewAction('ASSESSED'),'approve');
 assert.deepEqual(filterReviewApplications(loans,'PENDING','Aarav',{}).map(value=>value.state),['ASSESSED','APPLIED']);
});

test('lender drawer selection is explicit and dismissal survives a data refresh',()=>{
 const loans=[{id:'70000000-0000-4000-8000-000000000001'},{id:'70000000-0000-4000-8000-000000000002'}];
 assert.equal(resolveSelectedApplicationId(null,loans),null);
 const selected=resolveSelectedApplicationId(loans[1].id,loans);
 assert.equal(selected,loans[1].id);
 const dismissed=null;
 assert.equal(retainSelectedApplicationId(dismissed,[...loans]),null);
 assert.equal(retainSelectedApplicationId(selected,[loans[0]]),null);
});

test('lender drawer actions follow the authorized lifecycle and do not expose historical mutations',()=>{
 assert.deepEqual(loanActions('LENDER','APPLIED'),['assess','reject']);
 assert.deepEqual(loanActions('LENDER','ASSESSED'),['approve','reject']);
 assert.deepEqual(loanActions('LENDER','APPROVED'),['disburse']);
 assert.deepEqual(loanActions('LENDER','DISBURSED'),[]);
 assert.deepEqual(loanActions('LENDER','REPAID'),['release']);
 assert.deepEqual(loanActions('LENDER','RELEASED'),[]);
 assert.deepEqual(loanActions('LENDER','REJECTED'),[]);
});
