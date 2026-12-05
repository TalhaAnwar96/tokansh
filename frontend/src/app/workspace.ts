import type {Role} from '../demo/scenario.ts';
export const workspaceRoles=[{role:'INVESTOR' as const,label:'Investor',description:'Invest, manage your portfolio and unlock liquidity.'},{role:'LENDER' as const,label:'Lender',description:'Review applications and manage your institution’s loan book.'}];
export const landing=(role:Role)=>role==='LENDER'?'/lender-dashboard':'/overview';
export function loanActions(role:Role,state:string){
 if(role==='INVESTOR')return state==='DISBURSED'?['repay']:[];
 if(role!=='LENDER')return [];
 return state==='APPLIED'?['assess','reject']:state==='ASSESSED'?['approve','reject']:state==='APPROVED'?['disburse']:state==='REPAID'?['release']:[];
}
