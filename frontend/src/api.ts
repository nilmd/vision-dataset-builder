export type Status='pending'|'accepted'|'rejected';
export type Project={id:string;name:string;description:string;total:number;accepted:number;rejected:number};
export type Sample={id:string;filename:string;source:string;source_id:string;source_split:string;width:number;height:number;labels:string[];category:string;caption:string;author:string;license:string;source_uri:string;rights_evidence:string;rights_verified:boolean;status:Status;split:string;preview_url:string;sha256:string};
export type Job={id:string;status:string;total:number;processed:number;imported:number;message:string;config:{classes:string[];split:string;seed:number}};
export async function api<T>(url:string,options?:RequestInit):Promise<T>{
  const response=await fetch(url,options);
  if(!response.ok){let detail:unknown;try{detail=(await response.json()).detail}catch{detail=response.statusText}throw new Error(typeof detail==='string'?detail:JSON.stringify(detail)||'Request failed')}
  return response.json();
}
export const json=(method:string,body:unknown):RequestInit=>({method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
export function splitCounts(total:number){const validation=Math.round(total/6);return {train:total-validation,validation,test:0}}
