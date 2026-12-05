import {useEffect,useRef,useState} from 'react';
import type {CSSProperties,ReactNode} from 'react';

export function useReducedMotion(){
 const [reduced,setReduced]=useState(false);
 useEffect(()=>{
  const media=window.matchMedia('(prefers-reduced-motion: reduce)');
  const update=()=>setReduced(media.matches);
  update();
  media.addEventListener?.('change',update);
  return ()=>media.removeEventListener?.('change',update);
 },[]);
 return reduced;
}

/** Animates only on mount; background query refreshes do not replay it. */
export function useInitialChartAnimation(duration:number){
 const reduced=useReducedMotion();
 const started=useRef(false);
 const [active,setActive]=useState(false);
 useEffect(()=>{
  if(reduced||started.current)return;
  started.current=true;
  setActive(true);
  const timer=window.setTimeout(()=>setActive(false),duration+80);
  return ()=>window.clearTimeout(timer);
 },[duration,reduced]);
 return !reduced&&active;
}

export function MotionEntrance({children,index=0,className=''}:{children:ReactNode;index?:number;className?:string}){
 const style={'--motion-delay':`${Math.min(index,5)*65}ms`} as CSSProperties;
 return <div className={`dashboard-entrance ${className}`} style={style}>{children}</div>;
}
