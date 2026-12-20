import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { Pause, Play } from 'lucide-react'
import feathers from './assets/wand-feathers.webp'

const posters = [
  { id: 8228760, title: '宠物美容修剪' },
  { id: 1341870, title: '浴盆里的小猫' },
  { id: 8243991, title: '宠物洗护' },
  { id: 1550289, title: '给波斯猫冲洗毛发' },
  { id: 1659772, title: '宠物美容护理' },
  { id: 1555377, title: '裹着毛巾的猫咪和洗护用品', position: 'center 45%' },
]

export function Posters() {
  const [sweep, setSweep] = useState({ index: 0, right: true, progress: 0 })
  const elapsed = useRef(0)
  const { index, right, progress } = sweep
  const [paused, setPaused] = useState(() => matchMedia('(prefers-reduced-motion: reduce)').matches)
  useEffect(() => {
    const preference = matchMedia('(prefers-reduced-motion: reduce)')
    const change = () => setPaused(preference.matches)
    preference.addEventListener('change', change)
    return () => preference.removeEventListener('change', change)
  }, [])
  useEffect(() => {
    if (paused) return
    let previous = 0
    let frame = 0
    function tick(now: number) {
      if (previous) elapsed.current += Math.min(now - previous, 64)
      previous = now
      const duration = 4200
      const finished = elapsed.current >= duration
      if (finished) elapsed.current %= duration
      const progress = elapsed.current / duration
      setSweep(old => finished
        ? { index: (old.index + 1) % posters.length, right: !old.right, progress }
        : { ...old, progress })
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [paused])
  function selectPoster(i: number) {
    elapsed.current = 0
    setSweep({ index: i, right: true, progress: 0 })
  }
  const eased = (1 - Math.cos(progress * Math.PI)) / 2
  const x = (right ? eased : 1 - eased) * 100
  const angle = (right ? 1 : -1) * 8 * Math.sin(progress * Math.PI) ** 2
  // The pendant trails the moving rod and carries through each reversal.
  const phase = (right ? progress : 1 + progress) * Math.PI
  const swing = 23 * Math.sin(phase - 0.38) + 5 * Math.sin(5 * phase - 0.38)
  const style = {
    '--wipe-x': x + '%',
    '--lean': angle + 'deg',
    '--feather-swing': swing + 'deg',
  } as CSSProperties
  return <section className="sway-stage" style={style} aria-label="首页海报">
    <div className="sway-hero">
      {posters.map((item, i) => <img key={item.id}
        className={i === index ? 'visible' : i === (index + 1) % posters.length ? (right ? 'wipe-right' : 'wipe-left') : ''}
        src={'/posters/' + item.id + '.webp'} style={{ objectPosition: item.position }} alt={i === index ? item.title : ''}/>)}
      <div className="sway-shade"/>
      <div className="sway-toy" aria-hidden="true">
        <div className="toy-rod"/>
        <img className="toy-plume" src={feathers} alt="" draggable={false}/>
      </div>
      <div className="sway-title"><h1>宠物护理<br/>与医疗预约</h1></div>
      <div className="sway-controls">
        <button onClick={() => setPaused(!paused)} aria-label={paused ? '继续摆动' : '暂停摆动'}>
          {paused ? <Play size={15}/> : <Pause size={15}/>}</button>
        {posters.map((item,i) => <button key={item.id} className="slide-dot" aria-label={'切换到'+item.title}
          aria-pressed={i===index} onClick={()=>selectPoster(i)}><span/></button>)}
      </div>
    </div>
  </section>
}
