'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const ctx={require,process:{env:{}},exports:{},console,URL,Buffer,setTimeout,clearTimeout};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(__dirname,'../lambda/index.js'),'utf8')+'\nexports.test={refreshArtwork,setSpotifyState,syncSpeaker,speakerCommands,room};',ctx);
vm.runInContext("config.spotify='media_player.spotify';",ctx);
const {refreshArtwork,setSpotifyState,syncSpeaker,speakerCommands,room}=ctx.exports.test;
(async()=>{
 const state={playbackTargets:{spotify:'Test speaker',media:'media_player.test'},levels:[]};
 await refreshArtwork(state,{service_response:{result:{device:{name:'Test speaker'},item:{id:'abc',name:'Song',artists:[{name:'First'},{name:'Second'}]}}}});
 assert.equal(state.artist,'First, Second');
 assert.equal(setSpotifyState(state,{state:'playing',attributes:{source:'Test speaker',media_title:'Next',media_artist:'Next artist'}}),true);
 assert.equal(state.artist,'Next artist');
 setSpotifyState(state,{state:'playing',attributes:{source:'Test speaker',media_title:'No artist'}});
 assert.equal(state.artist,'','Missing metadata must clear the previous artist');
 vm.runInContext(`lookup=async()=>({state:'playing',attributes:{source:'Test speaker',media_title:'Live song',media_artist:'Fallback artist'}});ha=async()=>({service_response:{result:{device:{name:'Test speaker'},is_playing:true,item:{id:'live',name:'Live song',artists:[{name:'Live artist'}]}}}});`,ctx);
 await syncSpeaker(state,true);
 assert.equal(state.artist,'Live artist');
 assert.equal(speakerCommands(state).find(c=>c.componentId==='roomArtist').value,'Live artist');
 function find(v,id){if(v?.id===id)return v;if(v&&typeof v==='object')for(const child of Object.values(v)){const found=find(child,id);if(found)return found;}}
 const tree=room(state,false,5),artist=find(tree,'roomArtist');
 assert.equal(artist.text,'Live artist');
 assert.equal(artist.fontSize,15);
 console.log('Passed Spotify artist metadata, track changes, stale clearing and live display checks.');
})().catch(e=>{console.error(e);process.exitCode=1;});
