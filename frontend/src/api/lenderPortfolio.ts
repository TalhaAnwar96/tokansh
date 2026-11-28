import type {Loan} from './financing.ts';
import {eventInRange} from './lenderActivity.ts';

export type LenderRange='7'|'30'|'90'|'ALL';
export type FundedFilter='ALL'|'ACTIVE'|'CLOSED';

export const fundedStates=['DISBURSED','REPAID','RELEASED'] as const;
export const isFunded=(loan:Loan)=>fundedStates.includes(loan.state as typeof fundedStates[number]);
export const isClosed=(loan:Loan)=>loan.state==='REPAID'||loan.state==='RELEASED';
export const isActiveFunded=(loan:Loan)=>loan.state==='DISBURSED';

export function periodCutoff(range:LenderRange,now=Date.now()):number|null{return range==='ALL'?null:now-Number(range)*86400000;}
export function eventFor(loan:Loan,state:'DISBURSED'|'REPAID'){return loan.timeline.filter(event=>event.state===state).sort((a,b)=>Date.parse(b.timestamp)-Date.parse(a.timestamp))[0]||null;}
export function inPeriod(loan:Loan,state:'DISBURSED'|'REPAID',cutoff:number|null){const event=eventFor(loan,state);return !!event&&eventInRange(event.timestamp,cutoff);}

type LoanMoneyField='collateral_value_minor'|'principal_minor'|'repayment_minor';
function sum(loans:Loan[],field:LoanMoneyField){return loans.reduce((total,loan)=>total+BigInt(loan[field]),0n).toString();}
function repaidLoans(loans:Loan[]){return loans.filter(loan=>isClosed(loan)&&!!eventFor(loan,'REPAID'));}
export function principalRecovered(loans:Loan[]){return sum(repaidLoans(loans),'principal_minor');}
export function interestReceived(loans:Loan[]){return repaidLoans(loans).reduce((total,loan)=>total+(BigInt(loan.repayment_minor)-BigInt(loan.principal_minor)),0n).toString();}
export function totalRepayments(loans:Loan[]){return sum(repaidLoans(loans),'repayment_minor');}
export function outstandingPrincipal(loans:Loan[]){return sum(loans.filter(isActiveFunded),'principal_minor');}
export function disbursedPrincipal(loans:Loan[]){return sum(loans.filter(isFunded),'principal_minor');}

export function lenderMetrics(loans:Loan[],cutoff:number|null){
 const repaymentLoans=loans.filter(loan=>inPeriod(loan,'REPAID',cutoff));
 const disbursementLoans=loans.filter(loan=>inPeriod(loan,'DISBURSED',cutoff));
 const approved=loans.filter(loan=>loan.state==='APPROVED');
 const pending=loans.filter(loan=>loan.state==='APPLIED'||loan.state==='ASSESSED');
 return {pendingCount:pending.length,approvedCapital:sum(approved,'principal_minor'),approvedCount:approved.length,outstanding:outstandingPrincipal(loans),activeCount:loans.filter(isActiveFunded).length,periodDisbursed:sum(disbursementLoans,'principal_minor'),periodDisbursedCount:disbursementLoans.length,periodRepayments:sum(repaymentLoans,'repayment_minor'),periodRepaymentCount:repaymentLoans.length,periodInterest:interestReceived(repaymentLoans),fundedCount:loans.filter(isFunded).length,totalDisbursed:disbursedPrincipal(loans),recovered:principalRecovered(loans),totalRepayments:totalRepayments(loans),activeCollateral:sum(loans.filter(isActiveFunded),'collateral_value_minor')};
}

export function filterFunded(loans:Loan[],filter:FundedFilter,query:string,properties:Record<string,{name?:string;location?:string;ansh_symbol?:string}>){
 const needle=query.trim().toLowerCase();
 return loans.filter(loan=>{if(!isFunded(loan)||(filter==='ACTIVE'&&!isActiveFunded(loan))||(filter==='CLOSED'&&!isClosed(loan)))return false;const property=properties[loan.property_id];return !needle||[loan.id,loan.borrower_id,loan.borrower_name,loan.property_id,property?.name,property?.location,property?.ansh_symbol].filter((value):value is string=>typeof value==='string').some(value=>value.toLowerCase().includes(needle));}).sort((a,b)=>Date.parse(b.updated_at)-Date.parse(a.updated_at));
}

export function chartBuckets(loans:Loan[],state:'DISBURSED'|'REPAID',cutoff:number|null,range:LenderRange){
 const format=(date:Date)=>range==='7'||range==='30'?date.toLocaleDateString('en-IN',{day:'2-digit',month:'short'}):date.toLocaleDateString('en-IN',{month:'short',year:'2-digit'});
 const buckets=new Map<string,{label:string;value:string}>();
 for(const loan of loans){const event=eventFor(loan,state);if(!event||!eventInRange(event.timestamp,cutoff))continue;const date=new Date(event.timestamp);const label=format(date);const value=state==='DISBURSED'?loan.principal_minor:loan.repayment_minor;const previous=buckets.get(label);buckets.set(label,{label,value:previous?(BigInt(previous.value)+BigInt(value)).toString():value});}
 return [...buckets.values()];
}
