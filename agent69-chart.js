"use strict";
window.mountAgent69Chart = function (container, onInspect, onPoint) {
  const lib = window.LightweightCharts;
  if (!lib) return null;
  const format = value => value.toLocaleString(undefined,{maximumSignificantDigits:7});
  const chart = lib.createChart(container,{
    autoSize: true,
    layout:{background:{color:"#100e1d"},textColor:"#bcb4cf",attributionLogo:true},
    grid:{vertLines:{color:"#222035"},horzLines:{color:"#222035"}},
    timeScale:{timeVisible:true,secondsVisible:false,barSpacing:8,maxBarSpacing:20,rightOffset:3},
    rightPriceScale:{borderColor:"#2a253e",scaleMargins:{top:.08,bottom:.22}},
    crosshair:{mode:lib.CrosshairMode.Normal},
  });
  const candle = chart.addSeries(lib.CandlestickSeries,{
    upColor:"#32dca4",downColor:"#ff688a",wickUpColor:"#32dca4",wickDownColor:"#ff688a",
    borderVisible:false,priceFormat:{type:"custom",formatter:format,minMove:1e-15},
  });
  const volume = chart.addSeries(lib.HistogramSeries,{
    priceScaleId:"",priceLineVisible:false,lastValueVisible:false,priceFormat:{type:"volume"},
  });
  volume.priceScale().applyOptions({scaleMargins:{top:.82,bottom:0}});
  const average = chart.addSeries(lib.LineSeries,{
    color:"#ab89ff",lineWidth:2,priceLineVisible:false,lastValueVisible:false,
    autoscaleInfoProvider:()=>null,
  });
  let data, byTime = new Map(), prices = [], trends = [], drawings;
  function inspect(row){
    onInspect(row || data?.at(-1),data?.length || 0);
  }
  chart.subscribeCrosshairMove(event => inspect(byTime.get(event.time)));
  chart.subscribeClick(event => {
    if(!byTime.has(event.time) || !event.point)return;
    const price=candle.coordinateToPrice(event.point.y);
    if(Number.isFinite(price) && price>0)onPoint({time:event.time,price});
  });
  function setDrawings(marks) {
    if(drawings===marks)return;
    drawings=marks;
    prices.forEach(line=>candle.removePriceLine(line));prices=[];
    trends.forEach(series=>chart.removeSeries(series));trends=[];
    for(const mark of marks){
      if(mark.tool==="line" && mark.a.time!==mark.b.time && byTime.has(mark.a.time) && byTime.has(mark.b.time)){
        const series=chart.addSeries(lib.LineSeries,{color:"#b997ff",lineWidth:2,lastValueVisible:false,
          priceLineVisible:false,crosshairMarkerVisible:false,autoscaleInfoProvider:()=>null});
        series.setData([mark.a,mark.b].sort((a,b)=>a.time-b.time).map(point=>({time:point.time,value:point.price})));
        trends.push(series);
      }else if(mark.tool!=="line"){
        for(const ratio of mark.tool==="fib"?[0,.236,.382,.5,.618,.786,1]:[0]){
          prices.push(candle.createPriceLine({price:mark.a.price+ratio*(mark.b.price-mark.a.price),
            color:"#b997ff",lineStyle:lib.LineStyle.Dashed,lineWidth:1,axisLabelVisible:true,
            title:mark.tool==="fib"?String(ratio):""}));
        }
      }
    }
  }
  function setData(rows,marks,visible,indicator,preserve=false){
    if(data!==rows){
      const range=preserve?chart.timeScale().getVisibleLogicalRange():null;
      const shift=preserve&&data?.length?rows.findIndex(row=>row[0]===data[0][0]):-1;
      data=rows;drawings=null;byTime=new Map(rows.map(row=>[row[0],row]));
      focusIndex=null;
      candle.setData(rows.map(([time,open,high,low,close])=>({time,open,high,low,close})));
      volume.setData(rows.map(([time,open,,,close,value])=>({time,value,color:close>=open?"#247b68":"#883d55"})));
      const samples=[];
      let sum=0;
      rows.forEach(([time,,,,close],index)=>{
        sum+=close;
        if(index>=20)sum-=rows[index-20][4];
        if(index>=19)samples.push({time,value:sum/20});
      });
      average.setData(samples);
      if(range && shift>=0)chart.timeScale().setVisibleLogicalRange({from:range.from+shift,to:range.to+shift});
      else if(rows.length)chart.timeScale().setVisibleLogicalRange({from:rows.length-Math.max(visible,12),to:rows.length+2});
      inspect();
    }
    average.applyOptions({visible:indicator});
    setDrawings(marks);
  }
  function navigate(pan,zoom){
    const range=chart.timeScale().getVisibleLogicalRange();
    if(!range || !data?.length)return;
    const span=Math.min(Math.max(data.length+10,90),Math.max(12,range.to-range.from+zoom));
    const to=Math.min(data.length+3,Math.max(8,range.to+pan));
    chart.timeScale().setVisibleLogicalRange({from:to-span,to});
  }
  function atOlderBoundary(){
    const range=chart.timeScale().getVisibleLogicalRange();
    return range!==null && range.from<1;
  }
  let focusIndex;
  container.addEventListener("keydown",event=>{
    if(!data?.length || !["ArrowLeft","ArrowRight","Home","End","Escape"].includes(event.key))return;
    event.preventDefault();
    if(event.key==="Escape"){focusIndex=null;chart.clearCrosshairPosition();inspect();return;}
    const next=(focusIndex??data.length-1)+(event.key==="ArrowLeft"?-1:1);
    focusIndex=event.key==="Home"?0:event.key==="End"?data.length-1:Math.max(0,Math.min(data.length-1,next));
    const row=data[focusIndex];
    const range=chart.timeScale().getVisibleLogicalRange();
    if(range && (focusIndex<range.from || focusIndex>range.to))
      chart.timeScale().setVisibleLogicalRange({from:focusIndex-(range.to-range.from)+2,to:focusIndex+2});
    chart.setCrosshairPosition(row[4],row[0],candle);
    inspect(row);
  });
  return {setData,navigate,atOlderBoundary};
};
