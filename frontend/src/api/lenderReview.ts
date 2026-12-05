import type {FinanceState,Loan} from './financing.ts';

export type ReviewFilter='ALL'|'PENDING'|'APPROVED';
export type ReviewProperty={name?:string;location?:string;category?:string;ansh_symbol?:string};

export function resolveSelectedApplicationId(requestedId:string|null,loans:ReadonlyArray<Pick<Loan,'id'>>):string|null{
 if(!requestedId)return null;
 return loans.some(loan=>loan.id===requestedId)?requestedId:null;
}

export function retainSelectedApplicationId(selectedId:string|null,loans:ReadonlyArray<Pick<Loan,'id'>>):string|null{
 return selectedId&&loans.some(loan=>loan.id===selectedId)?selectedId:null;
}

export function reviewCategory(state:FinanceState):Exclude<ReviewFilter,'ALL'>|null{
 if(state==='APPLIED'||state==='ASSESSED')return 'PENDING';
 if(state==='APPROVED')return 'APPROVED';
 return null;
}
export function reviewAction(state:FinanceState){return state==='APPROVED'?'disburse':state==='ASSESSED'?'approve':'assess';}
export function reviewActionLabel(state:FinanceState){return state==='APPROVED'?'Disburse':'Review';}
export function operationalReviewCounts(loans:Loan[]){
 const actionable=loans.filter(loan=>reviewCategory(loan.state)!==null);
 return {all:actionable.length,pending:actionable.filter(loan=>reviewCategory(loan.state)==='PENDING').length,approved:actionable.filter(loan=>reviewCategory(loan.state)==='APPROVED').length};
}
export function filterReviewApplications(loans:Loan[],filter:ReviewFilter,query:string,properties:Record<string,ReviewProperty>){
 const needle=query.trim().toLowerCase();
 return loans.filter(loan=>reviewCategory(loan.state)!==null&& (filter==='ALL'||reviewCategory(loan.state)===filter)).filter(loan=>{
  if(!needle)return true;
  const property=properties[loan.property_id];
  return [loan.id,loan.borrower_id,loan.borrower_name,property?.name,property?.location,property?.ansh_symbol]
   .filter((value):value is string=>typeof value==='string').some(value=>value.toLowerCase().includes(needle));
 }).sort((a,b)=>{
  const priority=(loan:Loan)=>loan.state==='APPROVED'?1:0;
  return priority(a)-priority(b)||Date.parse(b.updated_at)-Date.parse(a.updated_at);
 });
}
