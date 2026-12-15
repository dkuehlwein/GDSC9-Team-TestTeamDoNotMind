// A lit Three.js globe wrapped in the app's own map (tools/bake-globe-texture.mjs).
// Pure function of its state: draw({ lng, lat, light, ring }) renders one frame, so any
// frame can be rendered on its own, in any order. No animation loop, no clock.
(function () {
  const DEG = Math.PI / 180;
  const FOV = 36.87; // MapLibre's default vertical field of view, so the 3D globe matches the plates

  window.Globe3D = function (canvas, opts) {
    const W = 1920, H = 1080;
    THREE.ColorManagement.enabled = false; // colours and texture pass through as authored
    const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, preserveDrawingBuffer: true });
    renderer.setPixelRatio(1);
    renderer.setSize(W, H, false);
    renderer.outputColorSpace = THREE.LinearSRGBColorSpace;
    renderer.setClearColor(0x000000, 0);

    // Sphere radius 1 at the origin; the camera distance makes its limb opts.radius px.
    const f = H / 2 / Math.tan((FOV / 2) * DEG);
    const d = Math.sqrt(1 + (f / opts.radius) ** 2);
    const camera = new THREE.PerspectiveCamera(FOV, W / H, 0.1, 100);
    camera.position.set(0, 0, d);
    // Put the globe centre at opts.cx, opts.cy (canvas px) by shifting the principal point.
    camera.setViewOffset(W, H, W / 2 - opts.cx, H / 2 - opts.cy, W, H);

    const scene = new THREE.Scene();
    const tilt = new THREE.Group(); // latitude
    scene.add(tilt);
    const uniforms = {
      map: { value: null },
      light: { value: 1 },
      lightDir: { value: new THREE.Vector3(-0.5, 0.55, 0.67).normalize() },
    };
    const material = new THREE.ShaderMaterial({
      uniforms,
      vertexShader: `
        varying vec2 vUv; varying vec3 vN;
        void main() {
          vUv = uv;
          vN = normalize(normalMatrix * normal);
          gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
        }`,
      fragmentShader: `
        uniform sampler2D map; uniform float light; uniform vec3 lightDir;
        varying vec2 vUv; varying vec3 vN;
        void main() {
          vec3 tex = texture2D(map, vUv).rgb;
          vec3 n = normalize(vN);
          float diff = max(dot(n, lightDir), 0.0);
          float shade = 0.84 + 0.26 * diff;                 // soft key from upper left
          shade *= mix(0.80, 1.0, smoothstep(0.0, 0.5, n.z)); // the limb falls off a little
          vec3 col = tex * mix(1.0, shade, light);           // light = 0 is the flat app map
          gl_FragColor = vec4(min(col, vec3(1.0)), 1.0);
        }`,
    });
    const globe = new THREE.Mesh(new THREE.SphereGeometry(1, 128, 96), material);
    tilt.add(globe);

    // Optional ring around the globe (the whole-ocean gauge), real 3D so the globe hides its back.
    let ring = null;
    if (opts.ringPx) {
      const rho = (opts.ringPx * d) / f;
      const tube = ((opts.ringTubePx || 6) * d) / f;
      ring = new THREE.Mesh(
        new THREE.TorusGeometry(rho, tube, 16, 256),
        new THREE.MeshBasicMaterial({ color: new THREE.Color(opts.ringColor || "#b9c6d2") }),
      );
      // Optional pixel offset, so the 3D ring lands exactly on the flat SVG ring it hands over to.
      const [ox, oy] = opts.ringOffsetPx || [0, 0];
      ring.position.set((ox * d) / f, (-oy * d) / f, 0);
      scene.add(ring);
    }

    const ready = new Promise((resolve, reject) => {
      new THREE.TextureLoader().load(
        opts.texture,
        (tex) => {
          tex.colorSpace = THREE.NoColorSpace;
          tex.anisotropy = renderer.capabilities.getMaxAnisotropy();
          tex.generateMipmaps = true;
          tex.minFilter = THREE.LinearMipmapLinearFilter;
          uniforms.map.value = tex;
          renderer.compile(scene, camera);
          resolve();
        },
        undefined,
        reject,
      );
    });

    function draw(s) {
      if (!uniforms.map.value) return;
      // Longitude L faces the camera when the sphere turns by -90deg - L (three.js puts lng 0 on +x).
      globe.rotation.y = (-90 - s.lng) * DEG;
      tilt.rotation.x = s.lat * DEG;
      uniforms.light.value = s.light;
      if (ring) {
        ring.visible = s.ring && s.ring.visible;
        if (ring.visible) {
          ring.rotation.set(s.ring.tilt * DEG, 0, s.ring.spin * DEG);
          ring.scale.setScalar(s.ring.scale);
        }
      }
      renderer.render(scene, camera);
    }
    return { ready, draw };
  };
})();
