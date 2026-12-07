'use strict';
const {Contract}=require('fabric-contract-api');
class ForensicAnchor extends Contract {
  async Publish(ctx,commit,digest){
    if(!/^[a-f0-9]{40}$/.test(commit)||!/^[a-f0-9]{64}$/.test(digest))throw Error('Invalid commit or SHA-256');
    // 只允许创建，不提供覆盖/删除；链上只存摘要与提交组织，不存案件内容。
    if((await ctx.stub.getState(commit)).length)throw Error('Snapshot already anchored');
    const receipt={git_commit:commit,manifest_sha256:digest,msp:ctx.clientIdentity.getMSPID(),transaction_id:ctx.stub.getTxID()};
    await ctx.stub.putState(commit,Buffer.from(JSON.stringify(receipt)));
    return JSON.stringify(receipt);
  }
  async Read(ctx,commit){const data=await ctx.stub.getState(commit);if(!data.length)throw Error('Unknown snapshot');return data.toString();}
}
module.exports.contracts=[ForensicAnchor];
