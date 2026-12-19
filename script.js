const library = [
  {title:"Dusk",artist:"Fenix",mood:"Chill",url:"dusk.mp3",color:"#7259b5"},
  {title:"Dreams in Motion",artist:"Fenix Sessions",mood:"Chill",duration:"5:03",url:"https://www.soundhelix.com/examples/mp3/SoundHelix-Song-1.mp3",color:"linear-gradient(135deg,#9d79d8,#30274f)"},
  {title:"Midnight Drive",artist:"The Night Collective",mood:"Energy",duration:"5:01",url:"https://www.soundhelix.com/examples/mp3/SoundHelix-Song-2.mp3",color:"linear-gradient(135deg,#e18b68,#663d59)"},
  {title:"Blue Horizon",artist:"Ocean Avenue",mood:"Chill",duration:"5:04",url:"https://www.soundhelix.com/examples/mp3/SoundHelix-Song-3.mp3",color:"linear-gradient(135deg,#69a9c8,#263b6a)"},
  {title:"Focus Flow",artist:"Ambient Works",mood:"Focus",duration:"5:02",url:"https://www.soundhelix.com/examples/mp3/SoundHelix-Song-4.mp3",color:"linear-gradient(135deg,#70b5a0,#24564f)"},
  {title:"Electric Skies",artist:"Nova Pulse",mood:"Energy",duration:"5:05",url:"https://www.soundhelix.com/examples/mp3/SoundHelix-Song-5.mp3",color:"linear-gradient(135deg,#e4a45f,#713d3d)"},
  {title:"Soft Lights",artist:"Afterglow",mood:"Focus",duration:"5:00",url:"https://www.soundhelix.com/examples/mp3/SoundHelix-Song-6.mp3",color:"linear-gradient(135deg,#9e9bd5,#444b77)"}
];
let tracks=library, request;
const audio=document.getElementById("audio"), list=document.getElementById("trackList");
let current=-1, filtered=[...tracks], shuffle=false, repeat=false, liked=new Set();
const $=id=>document.getElementById(id);
function render(items=filtered){
  list.innerHTML="";
  $("trackCount").textContent=items.length+" tracks";
  if(!items.length){list.innerHTML='<div class="empty-state">No tracks found. Try another search.</div>';return;}
  items.forEach((t,i)=>{
    const real=tracks.indexOf(t),row=document.createElement("div");
    row.className="track-row"+(real===current?" playing":"");
    row.innerHTML='<span class="track-number">'+String(i+1).padStart(2,"0")+'</span><span class="track-cover" style="background:'+t.color+'">♫</span><span class="track-info"><b></b><small></small></span><span class="track-mood">'+t.mood+'</span><button class="row-play" aria-label="Play track">'+(real===current&&!audio.paused?"Ⅱ":"▶")+'</button>';
    row.querySelector(".track-info b").textContent=t.title;
    row.querySelector(".track-info small").textContent=t.artist;
    row.addEventListener("click",()=>playTrack(real));
    list.appendChild(row);
  });
}
function playTrack(index){
  if(index<0||index>=tracks.length)return;
  current=index;const t=tracks[current];audio.src=t.url;startAudio();
  $("currentTitle").textContent=t.title;$("currentArtist").textContent=t.artist;$("currentCover").style.background=t.color;$("playButton").textContent="Ⅱ";$("likeButton").textContent=liked.has(tracks[current].url)?"♥":"♡";render();
}
function togglePlay(){if(current<0){playTrack(0);return;}if(audio.paused){startAudio();$("playButton").textContent="Ⅱ";}else{audio.pause();$("playButton").textContent="▶";}render();}
function next(){if(!tracks.length)return;let n;if(shuffle){n=Math.floor(Math.random()*tracks.length);}else{n=(current+1)%tracks.length;}playTrack(n);}
function previous(){if(audio.currentTime>3){audio.currentTime=0;return;}playTrack((current-1+tracks.length)%tracks.length);}
function time(s){if(!Number.isFinite(s))return"0:00";return Math.floor(s/60)+":"+String(Math.floor(s%60)).padStart(2,"0");}
$("playButton").addEventListener("click",togglePlay);$("nextButton").addEventListener("click",next);$("prevButton").addEventListener("click",previous);
$("shuffleButton").addEventListener("click",()=>{shuffle=!shuffle;$("shuffleButton").style.color=shuffle?"#c4b5fd":"";});
$("repeatButton").addEventListener("click",()=>{repeat=!repeat;$("repeatButton").style.color=repeat?"#c4b5fd":"";});
$("likeButton").addEventListener("click",()=>{if(current<0)return;liked.has(tracks[current].url)?liked.delete(tracks[current].url):liked.add(tracks[current].url);$("likeButton").textContent=liked.has(tracks[current].url)?"♥":"♡";});
$("volume").addEventListener("input",e=>audio.volume=Number(e.target.value));audio.volume=.75;
audio.addEventListener("timeupdate",()=>{if(audio.duration){$("progress").value=audio.currentTime/audio.duration*100;$("currentTime").textContent=time(audio.currentTime);$("duration").textContent=time(audio.duration);}});
$("progress").addEventListener("input",e=>{if(audio.duration)audio.currentTime=Number(e.target.value)/100*audio.duration;});
audio.addEventListener("ended",()=>{if(repeat){audio.currentTime=0;startAudio();}else next();});
$("searchInput").addEventListener("input",e=>{resetLibrary();const q=e.target.value.toLowerCase();filtered=tracks.filter(t=>(t.title+" "+t.artist+" "+t.mood).toLowerCase().includes(q));render();});
document.querySelectorAll("[data-mood]").forEach(btn=>btn.addEventListener("click",()=>{resetLibrary();const mood=btn.dataset.mood;filtered=mood==="All"?[...tracks]:tracks.filter(t=>t.mood===mood);$("searchInput").value="";render();document.querySelector("#library").scrollIntoView({behavior:"smooth"});}));
$("featuredPlay").addEventListener("click",()=>{resetLibrary();filtered=library;$("searchInput").value="";playTrack(0)});
$("newPlaylist").addEventListener("click",()=>{const name=prompt("Enter playlist name:");if(name&&name.trim()){const a=document.createElement("a");a.href="#library";a.textContent="♫ "+name.trim();$("playlistList").appendChild(a);}});
render();
function startAudio(){
  audio.play().catch(error=>{
    if(error.name==="AbortError") return;
    $("playButton").textContent="▶";
    $("notice").textContent="Stream unavailable. Play Dusk offline or choose another track.";
    render();
  });
}
function resetLibrary(){
  request?.abort();
  request=null;
  $("notice").textContent="";
  if(tracks===library && current===-1) return;
  audio.pause();
  audio.removeAttribute("src");
  audio.load();
  current=-1;
  tracks=library;
  $("currentTitle").textContent="Select a track";
  $("currentArtist").textContent="";
  $("playButton").textContent="▶";
}
async function searchOnline(){
  const term=$("searchInput").value.trim();
  if(!term){$("searchInput").focus();return;}
  resetLibrary();
  filtered=library;
  render();
  const controller=request=new AbortController();
  const timer=setTimeout(()=>controller.abort(),12000);
  const api="https://api.audius.co/v1/tracks/";
  $("notice").textContent="Searching Audius…";
  try{
    const query=new URLSearchParams({query:term,limit:20,app_name:"FenixMusic"});
    const response=await fetch(api+"search?"+query,{signal:controller.signal});
    if(!response.ok) throw Error();
    const {data}=await response.json();
    if(controller.signal.aborted) return;
    const results=data.filter(t=>t.id && t.is_streamable!==false && !t.is_stream_gated)
      .map(t=>({title:t.title,artist:t.user.name,mood:"Audius",color:"#7259b5",
        url:api+encodeURIComponent(t.id)+"/stream?app_name=FenixMusic"}));
    if(!results.length){$("notice").textContent="No playable Audius results. Try another artist.";return;}
    resetLibrary();
    tracks=filtered=results;
    current=-1;
    audio.pause();
    $("playButton").textContent="▶";
    $("notice").textContent="Audius results";
    render();
    $("library").scrollIntoView();
  }catch{
    if(controller===request) $("notice").textContent="Audius unavailable. Play Dusk offline.";
  }finally{clearTimeout(timer);}
}
$("online").onclick=searchOnline;
$("searchInput").onkeydown=e=>{if(e.key==="Enter") searchOnline();};
audio.onplaying=audio.onpause=()=>{
  $("playButton").textContent=audio.paused?"▶":"Ⅱ";
  render();
};
