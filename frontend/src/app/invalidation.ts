import type {QueryClient} from '@tanstack/react-query';

/**
 * Refresh observations owned by one authenticated investor.
 *
 * Every key includes the current user where the data is account-specific. This
 * keeps a successful mutation from refreshing another account's cache and
 * lets React Query discard stale responses when the authenticated identity
 * changes.
 */
export async function refreshInvestorObservations(cache:QueryClient,userId:string|undefined):Promise<void>{
 if(!userId)return;
 await Promise.all([
  cache.invalidateQueries({queryKey:['portfolio',userId],refetchType:'active'}),
  cache.invalidateQueries({queryKey:['ansh-balances',userId],refetchType:'active'}),
  cache.invalidateQueries({queryKey:['financing','loans',userId],refetchType:'active'}),
  cache.invalidateQueries({queryKey:['financing','eligibility',userId],refetchType:'active'}),
  cache.invalidateQueries({queryKey:['wallet','balance',userId],refetchType:'active'}),
  cache.invalidateQueries({queryKey:['wallet','activity',userId],refetchType:'active'}),
  cache.invalidateQueries({queryKey:['demo-wallet',userId],refetchType:'active'}),
  cache.invalidateQueries({queryKey:['marketplace-offerings'],refetchType:'active'}),
  cache.invalidateQueries({queryKey:['marketplace-properties'],refetchType:'active'}),
  cache.invalidateQueries({queryKey:['dashboard-offerings',userId],refetchType:'active'}),
  cache.invalidateQueries({queryKey:['dashboard-properties',userId],refetchType:'active'}),
  cache.invalidateQueries({queryKey:['issuer-properties',userId],refetchType:'active'}),
  cache.invalidateQueries({queryKey:['issuer-offerings',userId],refetchType:'active'}),
  cache.invalidateQueries({queryKey:['issuer-balance',userId],refetchType:'active'}),
  cache.invalidateQueries({queryKey:['issuer-issuance-state',userId],refetchType:'active'}),
 ]);
}
