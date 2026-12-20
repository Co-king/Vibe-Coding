
    const canvas = document.getElementById("grid-canvas");
    const ctx = canvas.getContext("2d");
    const frame = document.getElementById("logo-frame");
    const light = document.getElementById("filter-light");
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const tagline = document.querySelector(".tagline span");
    const taglineText = "坐而言不如起而行";
    let width = 0;
    let height = 0;
    let particles = [];
    let pointer = { x: -1000, y: -1000 };
    let frameRequest = 0;

    function resize() {
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      width = window.innerWidth;
      height = window.innerHeight;
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      const count = Math.min(100, Math.floor((width * height) / 10000));
      particles = Array.from({ length: count }, () => ({
        x: Math.random() * width,
        y: Math.random() * height,
        vx: (Math.random() - .5) * .22,
        vy: (Math.random() - .5) * .22,
        phase: Math.random() * Math.PI * 2,
        size: Math.random() * 1.1 + .45
      }));
      draw();
    }

    function draw() {
      ctx.clearRect(0, 0, width, height);
      for (let i = 0; i < particles.length; i++) {
        const a = particles[i];
        if (!reducedMotion) {
          a.x = (a.x + a.vx + width) % width;
          a.y = (a.y + a.vy + height) % height;
          a.phase += .025;
        }
        const pulse = a.size + Math.sin(a.phase) * .18;
        ctx.fillStyle = "rgba(255,255,255,.2)";
        ctx.beginPath();
        ctx.arc(a.x, a.y, Math.max(.15, pulse), 0, Math.PI * 2);
        ctx.fill();
        for (let j = i + 1; j < particles.length; j++) {
          const b = particles[j];
          const dx = a.x - b.x;
          const dy = a.y - b.y;
          const distance = Math.hypot(dx, dy);
          if (distance < 140) {
            ctx.strokeStyle = `rgba(255,255,255,${(1 - distance / 140) * .09})`;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(a.x, a.y);
            ctx.lineTo(b.x, b.y);
            ctx.stroke();
          }
        }
        const mx = pointer.x - a.x;
        const my = pointer.y - a.y;
        const mouseDistance = Math.hypot(mx, my);
        if (mouseDistance < 300) {
          ctx.strokeStyle = `rgba(255,255,255,${(1 - mouseDistance / 300) * .13})`;
          ctx.beginPath();
          ctx.moveTo(a.x, a.y);
          ctx.lineTo(pointer.x, pointer.y);
          ctx.stroke();
        }
      }
      if (!reducedMotion) frameRequest = requestAnimationFrame(draw);
    }

    function movePointer(event) {
      pointer = { x: event.clientX, y: event.clientY };
      const rect = document.getElementById("output-svg").getBoundingClientRect();
      const svgX = ((event.clientX - rect.left) / rect.width) * 2000;
      const svgY = ((event.clientY - rect.top) / rect.height) * 1262;
      light.setAttribute("x", svgX);
      light.setAttribute("y", svgY);
      const rotateX = ((event.clientY - height / 2) / (height / 2)) * -4;
      const rotateY = ((event.clientX - width / 2) / (width / 2)) * 4;
      frame.style.transform = `perspective(1000px) rotateX(${rotateX}deg) rotateY(${rotateY}deg)`;
      if (reducedMotion) draw();
    }

    function resetPointer() {
      pointer = { x: -1000, y: -1000 };
      frame.style.transform = "none";
    }

    function animateTagline() {
      let position = 0;
      let deleting = false;

      function step() {
        if (!deleting) {
          position += 1;
          tagline.textContent = taglineText.slice(0, position);
          if (position === taglineText.length) {
            deleting = true;
            window.setTimeout(step, 700);
            return;
          }
          window.setTimeout(step, 150);
          return;
        }

        position -= 1;
        tagline.textContent = taglineText.slice(0, position);
        if (position === 0) {
          deleting = false;
          window.setTimeout(step, 350);
          return;
        }
        window.setTimeout(step, 50);
      }

      if (reducedMotion) {
        tagline.textContent = taglineText;
      } else {
        window.setTimeout(step, 300);
      }
    }

    document.querySelectorAll("#output-svg path").forEach((shape, index) => {
      const length = shape.getTotalLength();
      shape.style.strokeDasharray = length;
      shape.style.strokeDashoffset = length;
      shape.animate(
        [{ strokeDashoffset: length }, { strokeDashoffset: 0 }],
        { duration: 1800, delay: index * 120, easing: "cubic-bezier(.4,0,.2,1)", fill: "forwards" }
      );
    });

    window.addEventListener("resize", resize, { passive: true });
    window.addEventListener("pointermove", movePointer, { passive: true });
    window.addEventListener("pointerleave", resetPointer, { passive: true });
    resize();
    if (reducedMotion) cancelAnimationFrame(frameRequest);
    animateTagline();
  