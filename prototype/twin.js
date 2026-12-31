(async () => {
  const stage = document.getElementById('twinStage');
  const fallback = document.getElementById('twinFallback');
  if (!stage || !fallback) return;
  try {
    const THREE = await import('https://fastly.jsdelivr.net/npm/three@0.160.0/build/three.module.js');
    let GLTFLoader = null, RoomEnvironment = null;
    try { ({ GLTFLoader } = await import('https://fastly.jsdelivr.net/npm/three@0.160.0/examples/jsm/loaders/GLTFLoader.js')); }
    catch (loaderErr) { console.warn('GLTFLoader unavailable, keep procedural models', loaderErr); }
    try { ({ RoomEnvironment } = await import('https://fastly.jsdelivr.net/npm/three@0.160.0/examples/jsm/environments/RoomEnvironment.js')); }
    catch (envErr) { console.warn('RoomEnvironment unavailable, keep basic lights', envErr); }
    let CANNON = null;
    try { CANNON = await import('https://fastly.jsdelivr.net/npm/cannon-es@0.20.0/dist/cannon-es.js'); }
    catch (physErr) { console.warn('cannon-es unavailable, keep kinematic physics fallback', physErr); }
    initTwin(THREE, GLTFLoader, RoomEnvironment, CANNON);
  } catch (err) {
    console.warn('twin init failed', err);
    fallback.textContent = '三维场景初始化失败：当前浏览器未能加载 WebGL 或 Three.js。二维态势、视频巡检与告警页面仍可正常使用。';
  }

  function initTwin(THREE, GLTFLoader, RoomEnvironment, CANNON) {
    const canvas = document.getElementById('twinCanvas');
    const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.10;

    let gpuName = 'WebGL';
    try {
      const gl = renderer.getContext();
      const dbg = gl.getExtension('WEBGL_debug_renderer_info');
      if (dbg) gpuName = String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) || gpuName);
    } catch (gpuErr) { /* WebGL renderer info unavailable */ }
    const softwareGL = /swiftshader|llvmpipe|software|basic render/i.test(gpuName);
    const gpuShort = (() => {
      const hit = gpuName.match(/NVIDIA|GeForce|RTX|GTX|AMD|Radeon|Intel|Apple|Mali|Adreno|SwiftShader/i);
      return hit ? hit[0] : (softwareGL ? '软件渲染' : gpuName.slice(0, 24));
    })();
    const DPR = Math.min(2, window.devicePixelRatio || 1);
    const QUALITY_PRESETS = {
      ultra:    { label: '极致', dpr: DPR, shadow: 4096, env: 0.72, aniso: 16, exposure: 1.14, dustOpacity: 0.40, dustSize: 0.30 },
      high:     { label: '高',   dpr: Math.min(1.5, DPR), shadow: 2048, env: 0.55, aniso: 8,  exposure: 1.10, dustOpacity: 0.34, dustSize: 0.27 },
      balanced: { label: '均衡', dpr: Math.min(1.25, DPR), shadow: 1024, env: 0.40, aniso: 4,  exposure: 1.06, dustOpacity: 0.28, dustSize: 0.24 },
      low:      { label: '流畅', dpr: Math.min(1, DPR),   shadow: 512,  env: 0.25, aniso: 2,  exposure: 1.04, dustOpacity: 0.22, dustSize: 0.22 }
    };
    const quality = {
      mode: 'auto', tier: softwareGL ? 'low' : 'ultra', scale: softwareGL ? 0.9 : 1,
      software: softwareGL, gpu: gpuName, fps: 0, lowStreak: 0, highStreak: 0
    };
    const currentPreset = () => QUALITY_PRESETS[quality.tier] || QUALITY_PRESETS.high;

    const scene = new THREE.Scene();
    const pickables = [];
    const envMats = new Set();
    let envTex = null, envDayTex = null, envNightTex = null, currentNightFlag = false;
    const setEnvironment = tex => {
      if (!tex) return;
      scene.environment = tex;
      envMats.forEach(m => { if (m && 'envMap' in m) { m.envMap = tex; m.needsUpdate = true; } });
    };
    if (RoomEnvironment) {
      try {
        const pmrem = new THREE.PMREMGenerator(renderer);
        const envScene = new RoomEnvironment();
        envTex = pmrem.fromScene(envScene, 0.04).texture;
        scene.environment = envTex;
        if (envScene.dispose) envScene.dispose();
        pmrem.dispose();
      } catch (envErr) { console.warn('RoomEnvironment setup failed', envErr); }
    }
    const useEnv = root => {
      if (!envTex) return;
      root.traverse(o => {
        if (!o.isMesh || !o.material) return;
        const mats = Array.isArray(o.material) ? o.material : [o.material];
        mats.forEach(m => {
          if (m && 'envMapIntensity' in m && !m.envMap) {
            m.envMap = scene.environment || envTex; m.envMapIntensity = nightIntensityBase(); m.needsUpdate = true; envMats.add(m);
          }
        });
      });
    };
    const fogDay = new THREE.Color(0xd8cbb6);
    const fogNight = new THREE.Color(0x0b161c);
    scene.fog = new THREE.Fog(fogDay, 38, 150);

    const camera = new THREE.PerspectiveCamera(42, 1, 0.1, 320);
    const target = new THREE.Vector3(0, -1.35, 0);
    const orbit = {
      theta: 0.72, phi: 1.06, radius: 28,
      vTheta: 0, vPhi: 0, auto: false,
      saved: { theta: 0.72, phi: 1.06, radius: 28 }
    };

    const loader = new THREE.TextureLoader();
    loader.setCrossOrigin('anonymous');
    const texUrl = id => {
      const img = document.getElementById(id);
      return img ? img.src : '';
    };
    const loadTex = (id, rx = 1, ry = 1) => {
      const url = texUrl(id);
      if (!url) return null;
      const t = loader.load(url);
      t.colorSpace = THREE.SRGBColorSpace;
      t.wrapS = t.wrapT = THREE.RepeatWrapping;
      t.repeat.set(rx, ry);
      t.anisotropy = Math.min(16, renderer.capabilities.getMaxAnisotropy());
      return t;
    };
    const loadDataTex = (id, rx = 1, ry = 1) => {
      const url = texUrl(id);
      if (!url) return null;
      const t = loader.load(url);
      t.wrapS = t.wrapT = THREE.RepeatWrapping;
      t.repeat.set(rx, ry);
      t.anisotropy = Math.min(16, renderer.capabilities.getMaxAnisotropy());
      return t;
    };

    const soilTex = loadTex('asset-soil', 9, 9);
    const wallTex = loadTex('asset-wall', 3, 1.4);
    const corrTex = loadTex('asset-corrugated', 1, 1);
    const concTex = loadTex('asset-concrete', 5, 5);
    const soilN = loadDataTex('asset-soil-normal', 9, 9);
    const soilR = loadDataTex('asset-soil-rough', 9, 9);
    const wallN = loadDataTex('asset-wall-normal', 3, 1.4);
    const wallR = loadDataTex('asset-wall-rough', 3, 1.4);
    const corrN = loadDataTex('asset-corr-normal', 1, 1);
    const corrR = loadDataTex('asset-corr-rough', 1, 1);
    const concN = loadDataTex('asset-conc-normal', 5, 5);
    const concR = loadDataTex('asset-conc-rough', 5, 5);
    const gravelTex = loadTex('asset-gravel', 4, 4);
    const gravelN = loadDataTex('asset-gravel-normal', 4, 4);
    const gravelR = loadDataTex('asset-gravel-rough', 4, 4);
    const dustNetTex = loadTex('asset-dustnet', 3, 3);
    const dustNetN = loadDataTex('asset-dustnet-normal', 3, 3);
    const dustNetR = loadDataTex('asset-dustnet-rough', 3, 3);
    const asphaltTex = loadTex('asset-asphalt', 6, 2);
    const asphaltN = loadDataTex('asset-asphalt-normal', 6, 2);
    const asphaltR = loadDataTex('asset-asphalt-rough', 6, 2);
    const steelPlateTex = loadTex('asset-steelplate', 2, 2);
    const steelPlateN = loadDataTex('asset-steelplate-normal', 2, 2);
    const steelPlateR = loadDataTex('asset-steelplate-rough', 2, 2);
    const bgDay = loadTex('asset-day');
    const bgNight = loadTex('asset-night');
    if (bgDay) { bgDay.wrapS = bgDay.wrapT = THREE.ClampToEdgeWrapping; scene.background = bgDay; }
    else scene.background = new THREE.Color(0xd8cbb6);

    // 360° 等距柱状 HDRI 环境：真实天光与工地环境反射，替代通用室内环境
    try {
      const pm = new THREE.PMREMGenerator(renderer);
      pm.compileEquirectangularShader();
      const loadEquirect = (id, isNight) => {
        const img = document.getElementById(id);
        if (!img || !img.src) return;
        loader.load(img.src, tex => {
          try {
            tex.mapping = THREE.EquirectangularReflectionMapping;
            tex.colorSpace = THREE.SRGBColorSpace;
            const rt = pm.fromEquirectangular(tex);
            if (isNight) envNightTex = rt.texture; else envDayTex = rt.texture;
            tex.dispose();
            if (isNight === currentNightFlag) {
              setEnvironment(rt.texture);
              envMats.forEach(m => { m.envMapIntensity = nightIntensityBase(); m.needsUpdate = true; });
            }
          } catch (e) { console.warn('equirect PMREM failed', e); }
        }, undefined, e => console.warn('equirect env load failed', e));
      };
      loadEquirect('asset-envday', false);
      loadEquirect('asset-envnight', true);
    } catch (envBuildErr) { console.warn('equirect setup failed', envBuildErr); }
    const nightIntensityBase = () => {
      try { return currentNightFlag ? 0.22 : currentPreset().env; } catch (e) { return 0.55; }
    };

    const soilMat = new THREE.MeshStandardMaterial({ map: soilTex || null, normalMap: soilN, roughnessMap: soilR, normalScale: new THREE.Vector2(1.25, 1.25), color: soilTex ? 0xffffff : 0xc7a87f, roughness: soilR ? 1.0 : 0.96, metalness: 0 });
    const wallMat = new THREE.MeshStandardMaterial({ map: wallTex || null, normalMap: wallN, roughnessMap: wallR, normalScale: new THREE.Vector2(1.35, 1.35), color: wallTex ? 0xffffff : 0x9a9488, roughness: wallR ? 1.0 : 0.86, metalness: 0.06, side: THREE.DoubleSide });
    const floorMat = new THREE.MeshStandardMaterial({ map: soilTex || null, normalMap: soilN, roughnessMap: soilR, normalScale: new THREE.Vector2(1.1, 1.1), color: soilTex ? 0xbdac8d : 0x8b7352, roughness: 1.0 });
    const padMat = new THREE.MeshStandardMaterial({ map: concTex || null, normalMap: concN, roughnessMap: concR, normalScale: new THREE.Vector2(1.15, 1.15), color: concTex ? 0xffffff : 0xaba598, roughness: concR ? 1.0 : 0.84, metalness: 0.02 });
    const gravelMat = new THREE.MeshStandardMaterial({ map: gravelTex || null, normalMap: gravelN, roughnessMap: gravelR, normalScale: new THREE.Vector2(1.5, 1.5), color: gravelTex ? 0xffffff : 0x8b7d68, roughness: gravelR ? 1.0 : 0.96, metalness: 0 });
    const dustNetMat = new THREE.MeshStandardMaterial({ map: dustNetTex || null, normalMap: dustNetN, roughnessMap: dustNetR, normalScale: new THREE.Vector2(1.2, 1.2), color: dustNetTex ? 0xffffff : 0x5e6b42, roughness: dustNetR ? 1.0 : 0.9, metalness: 0, side: THREE.DoubleSide });
    const asphaltMat = new THREE.MeshStandardMaterial({ map: asphaltTex || null, normalMap: asphaltN, roughnessMap: asphaltR, normalScale: new THREE.Vector2(1.2, 1.2), color: asphaltTex ? 0xffffff : 0x4b4a46, roughness: asphaltR ? 1.0 : 0.88, metalness: 0.02 });
    const steelPlateMat = new THREE.MeshPhysicalMaterial({ map: steelPlateTex || null, normalMap: steelPlateN, roughnessMap: steelPlateR, normalScale: new THREE.Vector2(1.6, 1.6), color: steelPlateTex ? 0xffffff : 0x566064, roughness: steelPlateR ? 1.0 : 0.46, metalness: steelPlateTex ? 0.68 : 0.4, clearcoat: 0.12, clearcoatRoughness: 0.35 });
    const blockMat = new THREE.MeshStandardMaterial({ map: concTex || null, normalMap: concN, roughnessMap: concR, normalScale: new THREE.Vector2(1.3, 1.3), color: concTex ? 0xe3dccd : 0xb5aea0, roughness: concR ? 1.0 : 0.9, metalness: 0.02 });
    const concreteMat = new THREE.MeshStandardMaterial({ color: 0xaba598, roughness: 0.86, metalness: 0.04 });
    const yellowMat = new THREE.MeshPhysicalMaterial({ color: 0xe2a01b, roughness: 0.38, metalness: 0.30, clearcoat: 0.62, clearcoatRoughness: 0.22 });
    const yellowDark = new THREE.MeshPhysicalMaterial({ color: 0xb77c0a, roughness: 0.5, metalness: 0.32, clearcoat: 0.32, clearcoatRoughness: 0.3 });
    const darkMetal = new THREE.MeshStandardMaterial({ color: 0x293a40, roughness: 0.46, metalness: 0.72 });
    const glassMat = new THREE.MeshPhysicalMaterial({ color: 0x1d3a45, roughness: 0.06, metalness: 0.08, clearcoat: 1.0, clearcoatRoughness: 0.04, transparent: true, opacity: 0.72 });
    const skinMat = new THREE.MeshStandardMaterial({ color: 0xdca37d, roughness: 0.8 });
    const vestMat = new THREE.MeshStandardMaterial({ color: 0xf26b1d, roughness: 0.68, emissive: 0x2a0d00, emissiveIntensity: 0.1 });
    const helmetMat = new THREE.MeshStandardMaterial({ color: 0xffd43b, roughness: 0.45, metalness: 0.08 });
    const redMat = new THREE.MeshBasicMaterial({ color: 0xd9480f });
    const whiteMat = new THREE.MeshBasicMaterial({ color: 0xf3efe5 });
    const redLightMat = new THREE.MeshBasicMaterial({ color: 0xff4d4f });

    /* ===== 地面、深基坑与支护墙 ===== */
    const groundGroup = new THREE.Group();
    const addSoilBox = (w, h, d, x, y, z) => {
      const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), soilMat);
      m.position.set(x, y, z); m.receiveShadow = true; groundGroup.add(m);
    };
    addSoilBox(70, 0.6, 27, 0, -0.3, -21.5);
    addSoilBox(70, 0.6, 27, 0, -0.3, 21.5);
    addSoilBox(23, 0.6, 16, 23.5, -0.3, 0);
    addSoilBox(23, 0.6, 16, -23.5, -0.3, 0);
    scene.add(groundGroup);

    // 坑周混凝土作业平台（高清混凝土地坪 PBR 贴图）
    const padGroup = new THREE.Group();
    [[27, 0.12, 2.7, 0, 0.06, -9.7], [27, 0.12, 2.7, 0, 0.06, 9.7], [2.7, 0.12, 16.4, -13.6, 0.06, 0], [2.7, 0.12, 16.4, 13.6, 0.06, 0]].forEach(([w, h, d, x, y, z]) => {
      const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), padMat);
      m.position.set(x, y, z); m.receiveShadow = true; m.castShadow = false; padGroup.add(m);
    });
    scene.add(padGroup);
    // 坑周施工道路（高清沥青贴图）与材料堆场铺路钢板
    const roadGroup = new THREE.Group();
    [[27, 0.06, 2.05, 0, 0.03, -12.25], [27, 0.06, 2.05, 0, 0.03, 12.25]].forEach(([w, h, d, x, y, z]) => {
      const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), asphaltMat);
      m.position.set(x, y, z); m.receiveShadow = true; roadGroup.add(m);
    });
    const steelYard = new THREE.Mesh(new THREE.BoxGeometry(7.2, 0.06, 5.2), steelPlateMat);
    steelYard.position.set(15.2, 0.03, -10.8); steelYard.receiveShadow = true; roadGroup.add(steelYard);
    scene.add(roadGroup);

    const pitFloor = new THREE.Mesh(new THREE.PlaneGeometry(17, 12), floorMat);
    pitFloor.rotation.x = -Math.PI / 2;
    pitFloor.position.y = -4.2;
    pitFloor.receiveShadow = true;
    scene.add(pitFloor);

    const makeQuad = (p1, p2, p3, p4) => {
      const g = new THREE.BufferGeometry();
      const v = new Float32Array([...p1, ...p2, ...p3, ...p1, ...p3, ...p4]);
      const uv = new Float32Array([0, 0, 1, 0, 1, 1, 0, 0, 1, 1, 0, 1]);
      g.setAttribute('position', new THREE.BufferAttribute(v, 3));
      g.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
      g.computeVertexNormals();
      const m = new THREE.Mesh(g, wallMat);
      m.receiveShadow = true;
      return m;
    };
    const addWall = (...pts) => {
      const m = makeQuad(...pts);
      m.userData.pick = 'wall'; pickables.push(m); scene.add(m);
    };
    addWall([-12, 0, -8], [12, 0, -8], [8.5, -4.2, -6], [-8.5, -4.2, -6]);
    addWall([12, 0, -8], [12, 0, 8], [8.5, -4.2, 6], [8.5, -4.2, -6]);
    addWall([12, 0, 8], [-12, 0, 8], [-8.5, -4.2, 6], [8.5, -4.2, 6]);
    addWall([-12, 0, 8], [-12, 0, -8], [-8.5, -4.2, -6], [-8.5, -4.2, 6]);

    // concrete cap on the pit rim
    [[25, 0.3, 0.55, 0, 0.15, -8.2], [25, 0.3, 0.55, 0, 0.15, 8.2], [0.55, 0.3, 16.4, 12.2, 0.15, 0], [0.55, 0.3, 16.4, -12.2, 0.15, 0]].forEach(([w, h, d, x, y, z]) => {
      const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), concreteMat);
      m.position.set(x, y, z); m.receiveShadow = true; scene.add(m);
    });

    // red/white safety fence：立柱 + 两道水平防护栏杆（北侧中部留作 R5 临边缺口演示段）
    const fenceGroup = new THREE.Group();
    let northGapPost = null;
    const addPost = (x, y, z, alt) => {
      const post = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.8, 0.14), alt ? redMat : whiteMat);
      post.position.set(x, y + 0.4, z); fenceGroup.add(post);
      if (z === -8.7 && x === 0) northGapPost = post;
    };
    let alt = false;
    for (let x = -12; x <= 12; x += 2) { addPost(x, 0, -8.7, alt); alt = !alt; }
    for (let x = -12; x <= 12; x += 2) { addPost(x, 0, 8.7, alt); alt = !alt; }
    for (let z = -8; z <= 8; z += 2) { addPost(12.7, 0, z, alt); alt = !alt; }
    for (let z = -8; z <= 8; z += 2) { addPost(-12.7, 0, z, alt); alt = !alt; }
    const fenceGapParts = [];
    const railGeo = new THREE.BoxGeometry(1.9, 0.055, 0.055);
    const railMatrices = [];
    const railDummy = new THREE.Object3D();
    const addRailPair = (x, z, rotY, toGap) => {
      for (const y of [0.34, 0.66]) {
        if (toGap) {
          const rail = new THREE.Mesh(railGeo, whiteMat);
          rail.position.set(x, y, z); rail.rotation.y = rotY;
          fenceGroup.add(rail); fenceGapParts.push(rail);
        } else {
          railMatrices.push({ x, y, z, rotY });
        }
      }
    };
    for (let x = -11; x <= 11; x += 2) {
      addRailPair(x, -8.7, 0, Math.abs(x) === 1);
      addRailPair(x, 8.7, 0, false);
    }
    for (let z = -7; z <= 7; z += 2) {
      addRailPair(12.7, z, Math.PI / 2, false);
      addRailPair(-12.7, z, Math.PI / 2, false);
    }
    if (railMatrices.length) {
      const railInst = new THREE.InstancedMesh(railGeo, whiteMat, railMatrices.length);
      railMatrices.forEach((m, i) => {
        railDummy.position.set(m.x, m.y, m.z); railDummy.rotation.set(0, m.rotY, 0); railDummy.updateMatrix();
        railInst.setMatrixAt(i, railDummy.matrix);
      });
      railInst.instanceMatrix.needsUpdate = true; railInst.receiveShadow = true; fenceGroup.add(railInst);
    }
    scene.add(fenceGroup);

    // spoil piles：碎石堆 + 防尘绿网覆盖
    [[-14, 0.9, -10, 2.3, 1.9, 'net'], [14, 0.8, -9.5, 2.8, 1.7, 'gravel'], [-14, 0.8, 10.5, 2.5, 1.8, 'net']].forEach(([x, y, z, r, h, kind]) => {
      const m = new THREE.Mesh(new THREE.ConeGeometry(r, h, 24), gravelMat);
      m.position.set(x, y, z); m.rotation.y = x * 0.2; m.castShadow = true; m.receiveShadow = true; scene.add(m);
      if (kind === 'net') {
        const cover = new THREE.Mesh(new THREE.ConeGeometry(r * 1.018, h * 1.012, 24, 1, true), dustNetMat);
        cover.position.set(x, y, z); cover.rotation.y = x * 0.2; cover.castShadow = true; cover.receiveShadow = true; scene.add(cover);
      }
    });

    // puddle on pit floor
    const puddleMat = new THREE.MeshPhysicalMaterial({ color: 0x3f7f90, transparent: true, opacity: 0.58, roughness: 0.05, metalness: 0.12, clearcoat: 1.0, clearcoatRoughness: 0.03 });
    const puddle = new THREE.Mesh(new THREE.CircleGeometry(2.1, 36), puddleMat);
    puddle.rotation.x = -Math.PI / 2; puddle.position.set(5.2, -4.11, 2.8); scene.add(puddle);

    // temporary ramp on the east side
    const rampAngle = Math.atan2(4.2, 9.5);
    const rampLen = Math.hypot(9.5, 4.2);
    const rampGroup = new THREE.Group();
    const rampMat = new THREE.MeshPhysicalMaterial({ map: steelPlateTex || concTex || wallTex || null, normalMap: steelPlateN || concN || wallN, roughnessMap: steelPlateR || concR || wallR, normalScale: new THREE.Vector2(1.5, 1.5), color: steelPlateTex ? 0xe9e4d9 : (concTex ? 0xd9cfbd : 0xaba598), roughness: (steelPlateR || concR || wallR) ? 1.0 : 0.93, metalness: steelPlateTex ? 0.5 : 0.04, clearcoat: steelPlateTex ? 0.12 : 0 });
    const rampDeck = new THREE.Mesh(new THREE.BoxGeometry(rampLen, 0.28, 4.2), rampMat);
    rampDeck.castShadow = false; rampDeck.receiveShadow = true; rampGroup.add(rampDeck);
    [-2.0, 2.0].forEach(z => {
      const curb = new THREE.Mesh(new THREE.BoxGeometry(rampLen, 0.16, 0.18), yellowDark);
      curb.position.set(0, 0.22, z); rampGroup.add(curb);
    });
    rampGroup.position.set(7.25, -2.1, 4);
    rampGroup.rotation.z = rampAngle;
    rampGroup.userData.pick = 'ramp'; pickables.push(rampGroup);
    scene.add(rampGroup);

    /* ===== 现场细节：装配式围挡、塔吊、材料堆场、防汛沙袋与灯杆 ===== */
    const detailGroup = new THREE.Group();
    detailGroup.name = 'site-details';
    const hoardBlue = new THREE.MeshPhysicalMaterial({ map: corrTex || null, normalMap: corrN, roughnessMap: corrR, normalScale: new THREE.Vector2(1.2, 1.2), color: corrTex ? 0xa8cfee : 0x255f86, roughness: corrR ? 1.0 : 0.62, metalness: 0.32, clearcoat: 0.35, clearcoatRoughness: 0.36 });
    const hoardWhite = new THREE.MeshPhysicalMaterial({ normalMap: corrN || null, roughnessMap: corrR || null, normalScale: new THREE.Vector2(1.2, 1.2), color: 0xe6e4da, roughness: corrR ? 1.0 : 0.68, metalness: 0.16, clearcoat: 0.28, clearcoatRoughness: 0.4 });
    const steelMat = new THREE.MeshStandardMaterial({ color: 0x485b60, roughness: 0.34, metalness: 0.78 });
    const rustMat = new THREE.MeshStandardMaterial({ color: 0x8b5a3c, roughness: 0.82, metalness: 0.25 });
    const hoardGeo = new THREE.BoxGeometry(2.02, 1.85, 0.08);
    const addHoardRow = (x0, x1, z, alongX = true) => {
      let idx = 0;
      for(let p = x0; p <= x1; p += 2.1, idx++){
        const panel = new THREE.Mesh(hoardGeo, idx % 2 ? hoardWhite : hoardBlue);
        if(alongX){ panel.position.set(p, 0.95, z); } else { panel.rotation.y = Math.PI / 2; panel.position.set(z, 0.95, p); }
        panel.castShadow = true; panel.receiveShadow = true; detailGroup.add(panel);
        const post = new THREE.Mesh(new THREE.BoxGeometry(0.09, 2.0, 0.09), steelMat);
        if(alongX) post.position.set(p - 1.0, 1.0, z); else post.position.set(z, 1.0, p - 1.0);
        detailGroup.add(post);
      }
    };
    addHoardRow(-19.2, 19.2, -13.4, true);
    addHoardRow(-12.5, 12.5, -18.6, false);
    // 南侧临边装配式围挡（留出东侧坡道视野）
    addHoardRow(-18.8, -3.5, 13.2, true);

    // 塔吊：格构式标准节 + 起重臂 + 配重 + 小车吊钩
    const craneGroup = new THREE.Group();
    craneGroup.position.set(-17.2, 0, -15.8);
    const craneMat = new THREE.MeshPhysicalMaterial({ color: 0xdfa21d, roughness: 0.36, metalness: 0.38, clearcoat: 0.55, clearcoatRoughness: 0.24 });
    const craneDark = new THREE.MeshStandardMaterial({ color: 0x2c3b40, roughness: 0.42, metalness: 0.62 });
    const mastH = 17.6, mw = 0.95;
    for(const sx of [-1, 1]) for(const sz of [-1, 1]){
      const chord = new THREE.Mesh(new THREE.BoxGeometry(0.14, mastH, 0.14), craneMat);
      chord.position.set(sx * mw / 2, mastH / 2, sz * mw / 2); chord.castShadow = true; craneGroup.add(chord);
    }
    for(let y = 0.7; y < mastH; y += 1.45){
      for(const sz of [-1, 1]){
        const h = new THREE.Mesh(new THREE.BoxGeometry(mw, 0.085, 0.085), craneMat);
        h.position.set(0, y, sz * mw / 2); craneGroup.add(h);
      }
      for(const sx of [-1, 1]){
        const h = new THREE.Mesh(new THREE.BoxGeometry(0.085, 0.085, mw), craneMat);
        h.position.set(sx * mw / 2, y, 0); craneGroup.add(h);
      }
      const diag = new THREE.Mesh(new THREE.BoxGeometry(1.62, 0.06, 0.06), craneMat);
      diag.position.set(0, y + 0.55, mw / 2); diag.rotation.z = y % 2.9 < 1.45 ? 0.78 : -0.78; craneGroup.add(diag);
    }
    const craneSlew = new THREE.Group();
    craneSlew.position.y = mastH;
    craneSlew.rotation.y = -0.62;
    craneGroup.add(craneSlew);
    const slewRing = new THREE.Mesh(new THREE.CylinderGeometry(0.82, 0.82, 0.34, 18), craneDark);
    slewRing.position.y = 0.12; craneSlew.add(slewRing);
    const craneCab = new THREE.Mesh(new THREE.BoxGeometry(1.2, 1.5, 1.1), hoardWhite);
    craneCab.position.set(0.85, 1.12, 0.55); craneCab.castShadow = true; craneSlew.add(craneCab);
    const craneCabGlass = new THREE.Mesh(new THREE.BoxGeometry(1.02, 0.62, 1.13), glassMat);
    craneCabGlass.position.set(0.9, 1.35, 0.55); craneSlew.add(craneCabGlass);
    // 起重臂格构
    const jibLen = 15.2, jibStart = 0.9;
    for(const sy of [-0.32, 0.32]) for(const sz of [-0.32, 0.32]){
      const chord = new THREE.Mesh(new THREE.BoxGeometry(jibLen, 0.085, 0.085), craneMat);
      chord.position.set(jibStart + jibLen / 2, 0.92 + sy, sz); chord.castShadow = true; craneSlew.add(chord);
    }
    for(let x = jibStart + 0.4; x < jibStart + jibLen; x += 1.65){
      const brace = new THREE.Mesh(new THREE.BoxGeometry(0.075, 0.075, 0.64), craneMat);
      brace.position.set(x, 0.92, 0); craneSlew.add(brace);
      const braceV = new THREE.Mesh(new THREE.BoxGeometry(0.075, 0.64, 0.075), craneMat);
      braceV.position.set(x, 0.92, 0.32); craneSlew.add(braceV);
      const braceV2 = braceV.clone(); braceV2.position.z = -0.32; craneSlew.add(braceV2);
      const diag = new THREE.Mesh(new THREE.BoxGeometry(1.55, 0.055, 0.055), craneMat);
      diag.position.set(x, 0.92, 0.32); diag.rotation.z = (Math.floor(x / 1.65) % 2) ? 0.65 : -0.65; craneSlew.add(diag);
    }
    // 平衡臂与配重
    const counterJib = new THREE.Mesh(new THREE.BoxGeometry(4.8, 0.22, 0.9), craneMat);
    counterJib.position.set(-2.4, 0.92, 0); counterJib.castShadow = true; craneSlew.add(counterJib);
    for(let i = 0; i < 3; i++){
      const cw = new THREE.Mesh(new THREE.BoxGeometry(0.72, 1.25, 1.35), concreteMat);
      cw.position.set(-3.55 - i * 0.74, 1.45, 0); cw.castShadow = true; craneSlew.add(cw);
    }
    // 塔帽与拉杆
    const towerHead = new THREE.Mesh(new THREE.ConeGeometry(0.52, 3.6, 4), craneMat);
    towerHead.rotation.y = Math.PI / 4; towerHead.position.set(0, 2.8, 0); towerHead.castShadow = true; craneSlew.add(towerHead);
    const addRod = (a, b, r = 0.045) => {
      const va = new THREE.Vector3(...a), vb = new THREE.Vector3(...b);
      const dir = new THREE.Vector3().subVectors(vb, va); const len = dir.length();
      const rod = new THREE.Mesh(new THREE.CylinderGeometry(r, r, len, 5), craneDark);
      rod.position.copy(va).add(vb).multiplyScalar(0.5);
      rod.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.normalize());
      craneSlew.add(rod);
    };
    addRod([0, 4.2, 0], [jibStart + jibLen * 0.55, 1.5, 0], 0.05);
    addRod([0, 4.2, 0], [jibStart + jibLen - 0.7, 1.2, 0], 0.04);
    addRod([0, 4.2, 0], [-4.1, 1.3, 0], 0.045);
    // 变幅小车、吊索与吊钩
    const trolley = new THREE.Mesh(new THREE.BoxGeometry(1.05, 0.28, 1.05), craneDark);
    trolley.position.set(11.4, 0.48, 0); craneSlew.add(trolley);
    // 吊钩组绕小车悬挂点做阻尼单摆：风载与塔吊回转会带动吊索和吊钩摆动
    const hookPivot = new THREE.Group();
    hookPivot.position.set(11.4, 0.48, 0); craneSlew.add(hookPivot);
    const cable = new THREE.Mesh(new THREE.CylinderGeometry(0.028, 0.028, 5.6, 6), craneDark);
    cable.position.set(0, -2.8, 0); hookPivot.add(cable);
    const hookBlock = new THREE.Mesh(new THREE.BoxGeometry(0.42, 0.45, 0.32), craneDark);
    hookBlock.position.set(0, -5.58, 0); hookPivot.add(hookBlock);
    const hookState = { ax: 0.035, az: 0.025, vx: 0, vz: 0 };
    const craneBeacon = new THREE.Mesh(new THREE.SphereGeometry(0.12, 10, 8), new THREE.MeshBasicMaterial({ color: 0xff4d4f }));
    craneBeacon.position.set(0, 4.66, 0); craneSlew.add(craneBeacon);
    scene.add(craneGroup);

    // 材料堆场：钢管、钢筋、电缆盘、沙袋
    const pipeGeo = new THREE.CylinderGeometry(0.16, 0.16, 5.2, 10);
    for(let row = 0; row < 3; row++) for(let i = 0; i < 4; i++){
      const pipe = new THREE.Mesh(pipeGeo, steelMat);
      pipe.rotation.z = Math.PI / 2; pipe.position.set(15.2, 0.18 + row * 0.3, -10.8 + i * 0.36 + (row % 2) * 0.12);
      pipe.castShadow = true; pipe.receiveShadow = true; detailGroup.add(pipe);
    }
    for(let i = 0; i < 6; i++){
      const rebar = new THREE.Mesh(new THREE.CylinderGeometry(0.025, 0.025, 4.4, 5), rustMat);
      rebar.rotation.z = Math.PI / 2; rebar.position.set(14.8, 0.14 + (i % 2) * 0.06, -9.25 + i * 0.08); detailGroup.add(rebar);
    }
    const cableDrum = new THREE.Mesh(new THREE.CylinderGeometry(0.56, 0.56, 0.42, 20), steelMat);
    cableDrum.position.set(12.4, 0.56, -10.9); cableDrum.rotation.x = Math.PI / 2; cableDrum.castShadow = true; detailGroup.add(cableDrum);
    for(let i = 0; i < 8; i++){
      const bag = new THREE.Mesh(new THREE.SphereGeometry(0.28, 8, 6), new THREE.MeshStandardMaterial({ color: 0xb8a987, roughness: 0.95 }));
      bag.scale.set(1.45, 0.46, 0.85); bag.position.set(-11.3 + i * 0.52, 0.14, 10.9 + (i % 2) * 0.18); bag.castShadow = true; detailGroup.add(bag);
    }
    // 四角照明灯杆（夜间点亮）
    const poleGroup = new THREE.Group();
    [[-10.8, -7.2], [10.8, -7.2], [-10.8, 7.2], [10.8, 7.2]].forEach(([x, z]) => {
      const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.07, 0.1, 5.6, 8), craneDark);
      pole.position.set(x, 2.8, z); pole.castShadow = true; poleGroup.add(pole);
      const arm = new THREE.Mesh(new THREE.BoxGeometry(0.07, 0.07, 1.0), craneDark);
      arm.position.set(x, 5.5, z + (z > 0 ? -0.45 : 0.45)); arm.rotation.x = 0.25; poleGroup.add(arm);
      const head = new THREE.Mesh(new THREE.BoxGeometry(0.55, 0.24, 0.32), craneDark);
      head.position.set(x, 5.44, z + (z > 0 ? -0.9 : 0.9)); poleGroup.add(head);
      const lamp = new THREE.Mesh(new THREE.BoxGeometry(0.44, 0.06, 0.24), new THREE.MeshBasicMaterial({ color: 0xfff1cf }));
      lamp.position.copy(head.position); lamp.position.y -= 0.13; poleGroup.add(lamp);
    });
    detailGroup.add(poleGroup);
    scene.add(detailGroup);

    // 接触阴影（径向渐变软阴影，增强设备与地面的接触真实感）
    const contactShadowTex = (() => {
      const c = document.createElement('canvas'); c.width = 128; c.height = 128;
      const x = c.getContext('2d');
      const g = x.createRadialGradient(64, 64, 4, 64, 64, 64);
      g.addColorStop(0, 'rgba(0,0,0,.68)'); g.addColorStop(.55, 'rgba(0,0,0,.32)'); g.addColorStop(1, 'rgba(0,0,0,0)');
      x.fillStyle = g; x.fillRect(0, 0, 128, 128);
      const t = new THREE.CanvasTexture(c); return t;
    })();
    const addContactShadow = (parent, w, d, opacity = 0.55, x = 0, z = 0) => {
      const m = new THREE.Mesh(new THREE.PlaneGeometry(w, d), new THREE.MeshBasicMaterial({ map: contactShadowTex, transparent: true, opacity, depthWrite: false }));
      m.rotation.x = -Math.PI / 2; m.position.set(x, 0.025, z); m.renderOrder = 1; parent.add(m);
    };

    /* ===== 刚体物理：cannon-es 重力、碰撞、玩家可推动的交通锥与油桶 ===== */
    let physics = null;
    const physicsProps = [];
    if (CANNON) {
      try {
        const pWorld = new CANNON.World({ gravity: new CANNON.Vec3(0, -9.82, 0) });
        pWorld.broadphase = new CANNON.SAPBroadphase(pWorld);
        pWorld.allowSleep = false;
        pWorld.defaultContactMaterial.friction = 0.55;
        pWorld.defaultContactMaterial.restitution = 0.16;
        const staticBox = (hx, hy, hz, x, y, z, rz = 0) => {
          const b = new CANNON.Body({ mass: 0, shape: new CANNON.Box(new CANNON.Vec3(hx, hy, hz)) });
          b.position.set(x, y, z);
          if (rz) b.quaternion.setFromEuler(0, 0, rz);
          pWorld.addBody(b);
          return b;
        };
        // 坑外地面（与可见土方地面一致）
        staticBox(35, 0.3, 13.5, 0, -0.18, -21.5);
        staticBox(35, 0.3, 13.5, 0, -0.18, 21.5);
        staticBox(11.5, 0.3, 8, 23.5, -0.18, 0);
        staticBox(11.5, 0.3, 8, -23.5, -0.18, 0);
        // 坑底、东侧坡道与坑底挡墙（坡道入口留空）
        staticBox(8.5, 0.25, 6, 0, -4.45, 0);
        staticBox(rampLen / 2, 0.16, 2.1, 7.25, -2.1, 4, rampAngle);
        staticBox(0.2, 2.2, 6.5, -8.8, -2.0, 0);
        staticBox(8.8, 2.2, 0.2, 0, -2.0, -6.3);
        staticBox(8.8, 2.2, 0.2, 0, -2.0, 6.3);
        staticBox(0.2, 2.2, 3.9, 8.8, -2.0, -2.1);

        const coneOrange = new THREE.MeshPhysicalMaterial({ color: 0xf0621a, roughness: 0.46, metalness: 0.05, clearcoat: 0.25, clearcoatRoughness: 0.3 });
        const coneWhite = new THREE.MeshStandardMaterial({ color: 0xf5f2e8, roughness: 0.38, metalness: 0.05 });
        const coneBaseMat = new THREE.MeshStandardMaterial({ color: 0x2c3437, roughness: 0.82 });
        const addProp = (mesh, x, y, z, shape, mass, damping = 0.18) => {
          mesh.traverse(o => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
          scene.add(mesh);
          const body = new CANNON.Body({ mass, shape, linearDamping: damping, angularDamping: 0.32 });
          body.position.set(x, y, z);
          pWorld.addBody(body);
          mesh.position.set(x, y, z);
          physicsProps.push({ mesh, body, home: { x, y, z } });
        };
        const boxShape = half => new CANNON.Box(new CANNON.Vec3(...half));
        const addCone = (x, z) => {
          const g = new THREE.Group();
          const base = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.055, 0.46), coneBaseMat); base.position.y = -0.27; g.add(base);
          const cone = new THREE.Mesh(new THREE.ConeGeometry(0.19, 0.56, 18), coneOrange); cone.position.y = 0; g.add(cone);
          const band = new THREE.Mesh(new THREE.CylinderGeometry(0.10, 0.135, 0.125, 18), coneWhite); band.position.y = 0.04; g.add(band);
          const stripe = new THREE.Mesh(new THREE.CylinderGeometry(0.155, 0.175, 0.045, 18), coneWhite); stripe.position.y = -0.15; g.add(stripe);
          addProp(g, x, -3.9, z, boxShape([0.23, 0.30, 0.23]), 1.15);
        };
        [[0.7, 3.0], [1.5, 1.6], [-0.8, -2.8], [2.8, -1.4]].forEach(([x, z]) => addCone(x, z));
        // 油桶
        const barrel = new THREE.Group();
        const drumMat = new THREE.MeshPhysicalMaterial({ color: 0x2c6b8a, roughness: 0.38, metalness: 0.55, clearcoat: 0.35, clearcoatRoughness: 0.3 });
        const drum = new THREE.Mesh(new THREE.CylinderGeometry(0.29, 0.29, 0.7, 20), drumMat); barrel.add(drum);
        [-0.24, 0, 0.24].forEach(y => {
          const ring = new THREE.Mesh(new THREE.TorusGeometry(0.295, 0.022, 8, 24), steelMat);
          ring.rotation.x = Math.PI / 2; ring.position.y = y; barrel.add(ring);
        });
        addProp(barrel, 6.2, -3.84, 1.2, boxShape([0.30, 0.36, 0.30]), 2.4, 0.24);

        // 可撞倒的混凝土砌块堆（南侧作业平台）
        const blockGeo = new THREE.BoxGeometry(0.9, 0.32, 0.44);
        const blockPositions = [
          [4.45, 0.28, 9.9], [5.4, 0.28, 9.9], [6.35, 0.28, 9.9],
          [4.92, 0.60, 9.9], [5.87, 0.60, 9.9]
        ];
        blockPositions.forEach(([x, y, z]) => {
          const m = new THREE.Mesh(blockGeo, blockMat);
          addProp(m, x, y, z, boxShape([0.45, 0.16, 0.22]), 3.4, 0.22);
        });
        // 坡道上可滚落的碎石（球体刚体，重力驱动沿坡道滚落）
        const rockGeo = new THREE.IcosahedronGeometry(0.18, 1);
        [[9.6, -0.50, 3.7], [10.3, -0.18, 4.4], [8.8, -0.90, 3.2]].forEach(([x, y, z], i) => {
          const m = new THREE.Mesh(i === 1 ? new THREE.IcosahedronGeometry(0.22, 1) : rockGeo, gravelMat);
          m.rotation.set(i * 0.7, i * 1.1, i * 0.4);
          addProp(m, x, y, z, new CANNON.Sphere(i === 1 ? 0.22 : 0.18), 0.7, 0.12);
        });
        const physCount = document.getElementById('twinWorldPhysics');
        if (physCount) physCount.textContent = `刚体 ${physicsProps.length} 件`;

        const playerBody = new CANNON.Body({
          mass: 0, type: CANNON.Body.KINEMATIC || 4, shape: new CANNON.Sphere(0.42)
        });
        playerBody.position.set(0, -60, 0);
        pWorld.addBody(playerBody);
        physics = { world: pWorld, playerBody };
      } catch (physInitErr) {
        console.warn('rigid body physics init failed, keep kinematic visuals', physInitErr);
        physics = null;
      }
    }
    function resetPhysicsProps() {
      if (!physics) return;
      physicsProps.forEach(pr => {
        pr.body.position.set(pr.home.x, pr.home.y, pr.home.z);
        pr.body.velocity.set(0, 0, 0); pr.body.angularVelocity.set(0, 0, 0);
        pr.body.quaternion.set(0, 0, 0, 1);
        pr.mesh.position.copy(pr.body.position);
        pr.mesh.quaternion.copy(pr.body.quaternion);
      });
      toast('物理道具已复位');
    }
    function kickPhysics() {
      if (!physics || !world.active) return;
      const dir = new THREE.Vector3(-Math.sin(world.yaw), 0, -Math.cos(world.yaw)).normalize();
      let nearest = null, best = 2.6;
      for (const pr of physicsProps) {
        const p = pr.body.position;
        const d = Math.hypot(p.x - world.pos.x, (p.y - (world.pos.y - 1.25)) * 0.55, p.z - world.pos.z);
        if (d < best) { best = d; nearest = pr; }
      }
      if (!nearest) { toast('附近没有可踢动的物理道具，靠近后再按 G'); return; }
      nearest.body.wakeUp();
      nearest.body.applyImpulse(new CANNON.Vec3(dir.x * 7.5, 3.0, dir.z * 7.5), new CANNON.Vec3(0, 0.08, 0));
      toast('已对物理道具施加冲量');
    }

    /* ===== 挖掘机 ===== */
    const excavator = new THREE.Group();
    excavator.position.set(-4.3, -4.2, 0);
    const exTracks = [];
    [-0.82, 0.82].forEach(z => {
      const track = new THREE.Mesh(new THREE.BoxGeometry(4.5, 0.62, 0.96), darkMetal);
      track.position.set(0, 0.36, z); track.castShadow = true; track.receiveShadow = true; excavator.add(track);
      [-1.5, 0, 1.5].forEach(x => {
        const wheel = new THREE.Mesh(new THREE.CylinderGeometry(0.34, 0.34, 0.98, 14), darkMetal);
        wheel.rotation.x = Math.PI / 2; wheel.position.set(x, 0.36, z); excavator.add(wheel);
      });
    });
    const exBase = new THREE.Mesh(new THREE.BoxGeometry(2.5, 0.5, 2.4), yellowDark);
    exBase.position.set(-0.1, 0.92, 0); exBase.castShadow = true; excavator.add(exBase);
    const exBody = new THREE.Mesh(new THREE.BoxGeometry(3.0, 1.15, 2.15), yellowMat);
    exBody.position.set(-0.25, 1.72, 0); exBody.castShadow = true; excavator.add(exBody);
    const exCab = new THREE.Mesh(new THREE.BoxGeometry(1.15, 1.45, 1.05), yellowMat);
    exCab.position.set(-0.65, 2.72, 0.48); exCab.castShadow = true; excavator.add(exCab);
    const exGlass = new THREE.Mesh(new THREE.BoxGeometry(1.16, 0.64, 0.86), glassMat);
    exGlass.position.set(-0.65, 2.82, 0.51); excavator.add(exGlass);
    const beacon = new THREE.Mesh(new THREE.SphereGeometry(0.1, 10, 10), redLightMat);
    beacon.position.set(-0.65, 3.53, 0.48); excavator.add(beacon);
    const boomPivot = new THREE.Group();
    boomPivot.position.set(0.95, 1.9, 0);
    const boom = new THREE.Mesh(new THREE.BoxGeometry(4.55, 0.55, 0.56), yellowMat);
    boom.position.set(2.1, 0, 0); boom.castShadow = true; boomPivot.add(boom);
    const armPivot = new THREE.Group();
    armPivot.position.set(4.05, 0, 0);
    const arm = new THREE.Mesh(new THREE.BoxGeometry(3.1, 0.42, 0.42), yellowMat);
    arm.position.set(1.35, 0, 0); arm.castShadow = true; armPivot.add(arm);
    const bucket = new THREE.Mesh(new THREE.BoxGeometry(0.9, 0.85, 0.95), darkMetal);
    bucket.position.set(2.95, -0.4, 0); bucket.rotation.z = -0.25; armPivot.add(bucket);
    armPivot.rotation.z = -1.38;
    boomPivot.add(armPivot);
    excavator.add(boomPivot);
    excavator.userData.pick = 'excavator'; pickables.push(excavator);
    scene.add(excavator);

    // hydraulic cylinders (decorative)
    const cylMat = new THREE.MeshStandardMaterial({ color: 0xaebcc0, roughness: 0.35, metalness: 0.7 });
    const boomCyl = new THREE.Mesh(new THREE.CylinderGeometry(0.08, 0.08, 1.7, 8), cylMat);
    boomCyl.position.set(0.8, 2.45, 0); boomCyl.rotation.z = -0.55; excavator.add(boomCyl);

    /* ===== 渣土车 ===== */
    const truck = new THREE.Group();
    const truckWhite = new THREE.MeshStandardMaterial({ color: 0xdfd9cb, roughness: 0.68, metalness: 0.12 });
    const truckBedMat = new THREE.MeshStandardMaterial({ color: 0x7a8a8d, roughness: 0.72, metalness: 0.25 });
    const chassis = new THREE.Mesh(new THREE.BoxGeometry(5.2, 0.45, 2.15), darkMetal);
    chassis.position.set(-0.1, 0.95, 0); chassis.castShadow = true; truck.add(chassis);
    const bed = new THREE.Mesh(new THREE.BoxGeometry(3.55, 1.75, 2.28), truckBedMat);
    bed.position.set(-0.85, 2.0, 0); bed.castShadow = true; truck.add(bed);
    const load = new THREE.Mesh(new THREE.BoxGeometry(3.25, 0.45, 2.02), soilMat);
    load.position.set(-0.85, 2.95, 0); truck.add(load);
    const cab = new THREE.Mesh(new THREE.BoxGeometry(1.65, 1.7, 2.1), truckWhite);
    cab.position.set(2.15, 1.7, 0); cab.castShadow = true; truck.add(cab);
    const cabGlass = new THREE.Mesh(new THREE.BoxGeometry(0.75, 0.7, 1.82), glassMat);
    cabGlass.position.set(2.53, 2.0, 0); truck.add(cabGlass);
    const wheelGroups = [];
    [-1.9, -0.65, 1.75].forEach(x => {
      [-1.12, 1.12].forEach(z => {
        const wheel = new THREE.Mesh(new THREE.CylinderGeometry(0.62, 0.62, 0.38, 16), darkMetal);
        wheel.rotation.x = Math.PI / 2; wheel.position.set(x, 0.62, z); wheel.castShadow = true;
        truck.add(wheel); wheelGroups.push(wheel);
      });
    });
    truck.position.set(6.5, -4.2, -3.2);
    truck.userData.pick = 'truck'; pickables.push(truck);
    scene.add(truck);

    /* ===== 作业人员 ===== */
    const createWorker = () => {
      const w = new THREE.Group();
      [-0.18, 0.18].forEach(x => {
        const leg = new THREE.Mesh(new THREE.CylinderGeometry(0.13, 0.15, 0.82, 8), darkMetal);
        leg.position.set(x, 0.42, 0); w.add(leg);
      });
      const torso = new THREE.Mesh(new THREE.CylinderGeometry(0.25, 0.3, 0.78, 10), vestMat);
      torso.position.set(0, 1.15, 0); torso.castShadow = true; w.add(torso);
      [-0.34, 0.34].forEach(x => {
        const arm = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.1, 0.72, 8), vestMat);
        arm.position.set(x, 1.18, 0); arm.rotation.z = x > 0 ? -0.15 : 0.15; w.add(arm);
      });
      const head = new THREE.Mesh(new THREE.SphereGeometry(0.21, 14, 12), skinMat);
      head.position.set(0, 1.73, 0); w.add(head);
      const helmet = new THREE.Mesh(new THREE.SphereGeometry(0.235, 14, 8, 0, Math.PI * 2, 0, Math.PI / 2), helmetMat);
      helmet.position.set(0, 1.8, 0); w.add(helmet);
      const brim = new THREE.Mesh(new THREE.CylinderGeometry(0.255, 0.255, 0.05, 16), helmetMat);
      brim.position.set(0, 1.79, 0); w.add(brim);
      return w;
    };
    const worker = createWorker();
    worker.position.set(-0.2, -4.2, 1.8);
    worker.userData.pick = 'worker'; pickables.push(worker);
    scene.add(worker);
    const worker2 = createWorker();
    worker2.scale.setScalar(0.95);
    worker2.position.set(10.2, 0, 9.2);
    worker2.userData.pick = 'worker2'; pickables.push(worker2);
    scene.add(worker2);
    // 接触阴影绑定到已创建机械/人员
    addContactShadow(excavator, 6.6, 4.0, 0.6, 0.3, 0);
    addContactShadow(truck, 7.0, 3.4, 0.58, -0.2, 0);
    addContactShadow(worker, 1.7, 1.7, 0.42);
    addContactShadow(worker2, 1.6, 1.6, 0.38);
    /* ===== CC0 glTF 模型（Grab3D Cozy Vehicles Kit）优先替换程序化低模 ===== */
    // 模型源：Grab3D（CC0 1.0），excavator-light.glb 与 dump-truck.glb；
    // 构建后端完整程序时 tools/build_web.py 会把下面 URL 替换成本地 ./assets/models/*.glb。
    const GLB_URLS = {
      excavator: 'https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/Xd5tbEztHotX2RxtevycBCymnzt',
      truck: 'https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/P85lbAkQ6oQk7ixKi9wcx5mrnEb',
      worker: 'https://media.doubao.com/space/api/box/stream/download/all_by_mount_point/UVAsbOwI2oozBhx5yanc645LnXb'
    };
    let gltfExcAnim = null;
    let gltfWheels = [];
    const gltfLoader = GLTFLoader ? new GLTFLoader() : null;
    if (gltfLoader) {
      gltfLoader.load(GLB_URLS.excavator, gltf => {
        const root = gltf.scene;
        root.rotation.y = Math.PI / 2; // 模型车头朝 +Z，转为朝 +X
        root.scale.setScalar(0.70);    // 8.4 m 实物缩到约 5.9 m，适配 17×12 m 坑底
        root.traverse(o => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
        useEnv(root);
        while (excavator.children.length) excavator.remove(excavator.children[0]);
        excavator.add(root);
        const upper = root.getObjectByName('excavator_upper');
        const boom = root.getObjectByName('excavator_boom');
        const arm = root.getObjectByName('excavator_arm');
        const bucket = root.getObjectByName('excavator_bucket');
        gltfExcAnim = {
          upper, boom, arm, bucket,
          upperY: upper ? upper.rotation.y : 0,
          boomX: boom ? boom.rotation.x : 0,
          armX: arm ? arm.rotation.x : 0,
          bucketX: bucket ? bucket.rotation.x : 0
        };
      }, undefined, err => console.warn('GLB excavator load failed, keep procedural model', err));
      gltfLoader.load(GLB_URLS.truck, gltf => {
        const root = gltf.scene;
        root.rotation.y = Math.PI / 2;
        root.scale.setScalar(0.64);    // 8.26 m 实物缩到约 5.3 m
        root.traverse(o => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
        useEnv(root);
        while (truck.children.length) truck.remove(truck.children[0]);
        truck.add(root);
        gltfWheels = [];
        root.traverse(o => { if (o.name && /wheel_(fl|fr|r1l|r1r|r2l|r2r)$/.test(o.name)) gltfWheels.push(o); });
      }, undefined, err => console.warn('GLB truck load failed, keep procedural model', err));
    }

    const dangerHalo = new THREE.Mesh(new THREE.RingGeometry(0.55, 0.68, 32), new THREE.MeshBasicMaterial({ color: 0xff4d4f, transparent: true, opacity: 0.85, side: THREE.DoubleSide, depthWrite: false }));
    dangerHalo.rotation.x = -Math.PI / 2;
    dangerHalo.position.y = 0.03;
    dangerHalo.visible = false;
    worker.add(dangerHalo);
    /* 悬浮告警标签：给 R5–R8 场景一个明确的三维现场标注（CanvasTexture 精灵） */
    const makeTextSprite = (text, accent = '#dc2626') => {
      const canvas = document.createElement('canvas');
      canvas.width = 1024; canvas.height = 160;
      const c2d = canvas.getContext('2d');
      const roundRect = (x, y, w, h, r) => { c2d.beginPath(); c2d.moveTo(x + r, y); c2d.arcTo(x + w, y, x + w, y + h, r); c2d.arcTo(x + w, y + h, x, y + h, r); c2d.arcTo(x, y + h, x, y, r); c2d.arcTo(x, y, x + w, y, r); c2d.closePath(); };
      c2d.fillStyle = 'rgba(8,14,18,.9)'; roundRect(6, 8, 1012, 144, 34); c2d.fill();
      c2d.lineWidth = 7; c2d.strokeStyle = accent; roundRect(6, 8, 1012, 144, 34); c2d.stroke();
      c2d.fillStyle = '#f8fafc'; c2d.font = '700 52px "Noto Sans SC","Microsoft YaHei",sans-serif';
      c2d.textAlign = 'center'; c2d.textBaseline = 'middle'; c2d.fillText(text, 512, 84);
      const tex = new THREE.CanvasTexture(canvas);
      tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 4;
      const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false, depthWrite: false }));
      sprite.scale.set(5.9, 0.93, 1); sprite.renderOrder = 30;
      return sprite;
    };
    const ppeLabel = makeTextSprite('R6 未戴安全帽 / 未穿反光背心', '#dc2626');
    ppeLabel.position.set(0, 3.55, 0); ppeLabel.visible = false; worker.add(ppeLabel);
    const workerGear = { helmet: [], vest: [] };
    const ppeBeacon = new THREE.Group();
    const ppeDiamond = new THREE.Mesh(new THREE.OctahedronGeometry(0.28, 0), new THREE.MeshBasicMaterial({ color: 0xff4d4f }));
    const ppeRing = new THREE.Mesh(new THREE.TorusGeometry(0.48, 0.045, 8, 28), new THREE.MeshBasicMaterial({ color: 0xffd43b }));
    ppeRing.rotation.x = Math.PI / 2; ppeBeacon.add(ppeDiamond, ppeRing);
    ppeBeacon.position.set(0, 2.65, 0); ppeBeacon.visible = false; worker.add(ppeBeacon);
    if (gltfLoader) {
      gltfLoader.load(GLB_URLS.worker, gltf => {
        const base = gltf.scene;
        base.traverse(o => {
          if (o.isMesh) {
            o.castShadow = true; o.receiveShadow = true;
            const mname = String((o.material && o.material.name) || '').toLowerCase();
            if (mname.startsWith('yellow')) workerGear.helmet.push(o);
            else if (mname.startsWith('orange')) workerGear.vest.push(o);
          }
        });
        useEnv(base);
        // 保留告警可视化组件（危险光圈 / PPE 标识 / 悬浮标签），仅替换程序化身体几何
        [...worker.children].forEach(c => { if (c !== dangerHalo && c !== ppeBeacon && c !== ppeLabel) worker.remove(c); });
        worker.add(base);
        if (scenario === 'ppe') {
          workerGear.helmet.forEach(m => { m.visible = false; });
          workerGear.vest.forEach(m => { m.visible = false; });
        }
        const clone = base.clone(true);
        while (worker2.children.length) worker2.remove(worker2.children[0]);
        worker2.add(clone);
        worker2.rotation.y = Math.PI; // 地面监护人员面向基坑
      }, undefined, err => console.warn('GLB worker load failed, keep procedural worker', err));
    }

    /* ===== 风险半径、危险连线、传感器标记 ===== */
    const ringMat = new THREE.MeshBasicMaterial({ color: 0xff922b, transparent: true, opacity: 0.55, side: THREE.DoubleSide, depthWrite: false });
    const ringFillMat = new THREE.MeshBasicMaterial({ color: 0xff922b, transparent: true, opacity: 0.06, side: THREE.DoubleSide, depthWrite: false });
    const ring = new THREE.Mesh(new THREE.RingGeometry(4.05, 4.25, 72), ringMat);
    ring.rotation.x = -Math.PI / 2; ring.position.set(-4.3, -4.11, 0); scene.add(ring);
    const ringFill = new THREE.Mesh(new THREE.CircleGeometry(4.05, 64), ringFillMat);
    ringFill.rotation.x = -Math.PI / 2; ringFill.position.set(-4.3, -4.12, 0); scene.add(ringFill);

    const lineGeom = new THREE.BufferGeometry();
    lineGeom.setAttribute('position', new THREE.BufferAttribute(new Float32Array(6), 3));
    const hazardLine = new THREE.Line(lineGeom, new THREE.LineBasicMaterial({ color: 0xff4d4f, transparent: true, opacity: 1, depthTest: false }));
    hazardLine.visible = false; hazardLine.renderOrder = 10; scene.add(hazardLine);

    const sensorBeacon = new THREE.Group();
    const beaconBall = new THREE.Mesh(new THREE.SphereGeometry(0.24, 14, 12), new THREE.MeshBasicMaterial({ color: 0xff4d4f }));
    sensorBeacon.add(beaconBall);
    const beaconHalo = new THREE.Mesh(new THREE.RingGeometry(0.42, 0.52, 28), new THREE.MeshBasicMaterial({ color: 0xff6b6b, transparent: true, opacity: 0.6, side: THREE.DoubleSide, depthWrite: false }));
    beaconHalo.rotation.x = -Math.PI / 2; beaconHalo.position.y = -0.02; sensorBeacon.add(beaconHalo);
    const rainLabel = makeTextSprite('R8 暴雨工况 · 水位 +0.62 m/h', '#0e7490');
    rainLabel.position.set(0, 1.35, 0); rainLabel.visible = false; sensorBeacon.add(rainLabel);
    sensorBeacon.position.set(8.2, -2.2, -6.15);
    sensorBeacon.userData.pick = 'sensor'; pickables.push(sensorBeacon);
    sensorBeacon.visible = false; scene.add(sensorBeacon);

    /* ===== 深基坑专项场景可视化：临边缺口 / 坑边堆载 / 暴雨 ===== */
    const edgeMarker = new THREE.Group();
    const edgeRingMat = new THREE.MeshBasicMaterial({ color: 0xff4d4f, transparent: true, opacity: 0.8, side: THREE.DoubleSide, depthWrite: false });
    const edgeRing = new THREE.Mesh(new THREE.RingGeometry(0.95, 1.16, 40), edgeRingMat);
    edgeRing.rotation.x = -Math.PI / 2; edgeRing.position.y = 0.05; edgeMarker.add(edgeRing);
    const gapPlaneMat = new THREE.MeshBasicMaterial({ color: 0xff4d4f, transparent: true, opacity: 0.28, side: THREE.DoubleSide, depthWrite: false });
    const gapPlane = new THREE.Mesh(new THREE.PlaneGeometry(3.4, 1.0), gapPlaneMat);
    gapPlane.position.set(0, 0.62, 0); edgeMarker.add(gapPlane);
    const gapCone = new THREE.Mesh(new THREE.ConeGeometry(0.22, 0.55, 4), new THREE.MeshBasicMaterial({ color: 0xff3b3b }));
    gapCone.position.set(0, 1.75, 0); gapCone.rotation.y = Math.PI / 4; edgeMarker.add(gapCone);
    const edgeLabel = makeTextSprite('R5 临边防护缺失 · 人员距边 1.4 m', '#dc2626');
    edgeLabel.position.set(0, 2.7, 0); edgeMarker.add(edgeLabel);
    edgeMarker.position.set(0.0, 0.02, -8.15); edgeMarker.visible = false; scene.add(edgeMarker);

    const surchargeMarker = new THREE.Group();
    const surchargeRingMat = new THREE.MeshBasicMaterial({ color: 0xff4d4f, transparent: true, opacity: 0.85, side: THREE.DoubleSide, depthWrite: false });
    const surchargeRing = new THREE.Mesh(new THREE.RingGeometry(1.72, 1.9, 48), surchargeRingMat);
    surchargeRing.rotation.x = -Math.PI / 2; surchargeRing.position.set(5.4, 0.08, 9.9); surchargeMarker.add(surchargeRing);
    const surchargeZoneMat = new THREE.MeshBasicMaterial({ color: 0xff6b3d, transparent: true, opacity: 0.24, side: THREE.DoubleSide, depthWrite: false });
    const surchargeZone = new THREE.Mesh(new THREE.PlaneGeometry(3.7, 1.55), surchargeZoneMat);
    surchargeZone.rotation.x = -Math.PI / 2; surchargeZone.position.set(5.4, 0.06, 9.9); surchargeMarker.add(surchargeZone);
    const surchargeArrow = new THREE.Mesh(new THREE.ConeGeometry(0.3, 1.0, 4), new THREE.MeshBasicMaterial({ color: 0xff4d4f }));
    surchargeArrow.rotation.x = Math.PI; surchargeArrow.position.set(5.4, 2.35, 9.9); surchargeMarker.add(surchargeArrow);
    const surchargeLabel = makeTextSprite('R7 堆载 28 kPa · 距边 1.2 m', '#ea580c');
    surchargeLabel.position.set(5.4, 3.4, 9.9); surchargeMarker.add(surchargeLabel);
    surchargeMarker.visible = false; scene.add(surchargeMarker);

    const rainCount = 900;
    const rainPositions = new Float32Array(rainCount * 6);
    const rainDrops = [];
    for (let i = 0; i < rainCount; i++) {
      const d = { x: -16 + Math.random() * 32, y: Math.random() * 16, z: -12 + Math.random() * 24, len: 0.55 + Math.random() * 0.9, speed: 11 + Math.random() * 8 };
      rainDrops.push(d);
      const o = i * 6;
      rainPositions[o] = d.x; rainPositions[o + 1] = d.y; rainPositions[o + 2] = d.z;
      rainPositions[o + 3] = d.x + 0.08; rainPositions[o + 4] = d.y - d.len; rainPositions[o + 5] = d.z;
    }
    const rainGeo = new THREE.BufferGeometry();
    rainGeo.setAttribute('position', new THREE.BufferAttribute(rainPositions, 3));
    const rainSystem = new THREE.LineSegments(rainGeo, new THREE.LineBasicMaterial({ color: 0xbfe3f2, transparent: true, opacity: 0.46 }));
    rainSystem.frustumCulled = false; rainSystem.visible = false; scene.add(rainSystem);
    let puddleWetScale = 1;

    const selBox = new THREE.BoxHelper(new THREE.Object3D(), 0x35d6c4);
    selBox.material.depthTest = false; selBox.material.transparent = true; selBox.material.opacity = 0.95;
    selBox.renderOrder = 20; selBox.visible = false; scene.add(selBox);

    /* ===== 灯光 ===== */
    const hemi = new THREE.HemisphereLight(0xeaf1eb, 0x6f5c43, 1.1);
    scene.add(hemi);
    const sun = new THREE.DirectionalLight(0xffefd0, 2.0);
    sun.position.set(-18, 28, 16);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    sun.shadow.camera.left = -26; sun.shadow.camera.right = 26;
    sun.shadow.camera.top = 24; sun.shadow.camera.bottom = -24;
    sun.shadow.camera.near = 1; sun.shadow.camera.far = 70;
    sun.shadow.bias = -0.00035; sun.shadow.normalBias = 0.025;
    scene.add(sun);
    const fill = new THREE.DirectionalLight(0x9ab8c6, 0.42);
    fill.position.set(20, 12, -18); scene.add(fill);
    const nightGroup = new THREE.Group();
    [[-10.8, 5.3, -6.3, 16], [10.8, 5.3, -6.3, 16], [-10.8, 5.3, 6.3, 16], [10.8, 5.3, 6.3, 16]].forEach(([x, y, z, d]) => {
      const p = new THREE.PointLight(0xffb35c, 0, d, 2);
      p.position.set(x, y, z); nightGroup.add(p);
      const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.16, 8, 8), new THREE.MeshBasicMaterial({ color: 0xffd08a }));
      bulb.position.copy(p.position); nightGroup.add(bulb);
    });
    nightGroup.visible = false; scene.add(nightGroup);

    /* ===== 扬尘粒子 ===== */
    const dustCount = 130;
    const dustGeo = new THREE.BufferGeometry();
    const dustPos = new Float32Array(dustCount * 3);
    const dustVel = new Float32Array(dustCount * 3);
    for (let i = 0; i < dustCount; i++) {
      dustPos[i * 3] = -12 + Math.random() * 24;
      dustPos[i * 3 + 1] = -4 + Math.random() * 3.8;
      dustPos[i * 3 + 2] = -8 + Math.random() * 16;
      dustVel[i * 3] = (Math.random() - 0.5) * 0.35;
      dustVel[i * 3 + 1] = 0.18 + Math.random() * 0.35;
      dustVel[i * 3 + 2] = (Math.random() - 0.5) * 0.35;
    }
    dustGeo.setAttribute('position', new THREE.BufferAttribute(dustPos, 3));
    const dustTex = (() => {
      const c = document.createElement('canvas'); c.width = 32; c.height = 32;
      const x = c.getContext('2d');
      const g = x.createRadialGradient(16, 16, 1, 16, 16, 16);
      g.addColorStop(0, 'rgba(255,255,255,.65)'); g.addColorStop(1, 'rgba(255,255,255,0)');
      x.fillStyle = g; x.fillRect(0, 0, 32, 32);
      const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t;
    })();
    const dustMat = new THREE.PointsMaterial({ map: dustTex, color: 0xd2b48c, size: 0.26, transparent: true, opacity: 0.34, depthWrite: false, sizeAttenuation: true });
    const dust = new THREE.Points(dustGeo, dustMat);
    scene.add(dust);

    /* ===== 画质档位：默认 GPU 拉满 / 无显卡自动低档，可在界面手动指定 ===== */
    function updateQualityText(){
      const p = currentPreset();
      const sel = document.getElementById('twinQualitySelect');
      if (sel && sel.value !== quality.mode) sel.value = quality.mode;
      const info = document.getElementById('twinQualityInfo');
      if (info) {
        info.textContent = `${p.label} · ${quality.mode === 'auto' ? '自动' : '手动'} · ${Math.round(quality.scale * 100)}% · ${softwareGL ? 'CPU/软件' : gpuShort}`;
        info.title = `检测到的 WebGL 渲染器：${gpuName}`;
      }
      const wq = document.getElementById('twinWorldQuality');
      if (wq) wq.textContent = `画质 ${p.label} · 分辨率 ${Math.round(quality.scale * 100)}% · ${softwareGL ? '软件渲染' : gpuShort}`;
      const backend = document.getElementById('twinBackend');
      if (backend) backend.textContent = `WebGL · PBR · ${p.label}`;
    }
    function applyRendererScale(){
      const p = currentPreset();
      const ratio = Math.max(0.5, Math.min(2, p.dpr * quality.scale));
      renderer.setPixelRatio(ratio);
      const w = stage.clientWidth, h = stage.clientHeight;
      if (w && h) renderer.setSize(w, h, false);
    }
    function applyQuality(){
      const p = currentPreset();
      applyRendererScale();
      const shadowSize = Math.min(p.shadow, renderer.capabilities.maxTextureSize || 2048);
      sun.shadow.mapSize.set(shadowSize, shadowSize);
      if (sun.shadow.map) { try { sun.shadow.map.dispose(); } catch(e){} sun.shadow.map = null; }
      sun.shadow.needsUpdate = true;
      [soilTex, wallTex, corrTex, concTex, gravelTex, dustNetTex, asphaltTex, steelPlateTex, soilN, soilR, wallN, wallR, corrN, corrR, concN, concR, gravelN, gravelR, dustNetN, dustNetR, asphaltN, asphaltR, steelPlateN, steelPlateR].filter(Boolean).forEach(t => {
        t.anisotropy = Math.min(p.aniso, renderer.capabilities.getMaxAnisotropy());
        t.needsUpdate = true;
      });
      dustMat.opacity = p.dustOpacity; dustMat.size = p.dustSize;
      renderer.toneMappingExposure = night ? 0.99 : p.exposure;
      envMats.forEach(m => { m.envMapIntensity = night ? Math.max(0.14, p.env * 0.3) : p.env; });
      updateQualityText();
    }
    const qualitySelect = document.getElementById('twinQualitySelect');
    if (qualitySelect) {
      qualitySelect.addEventListener('change', () => {
        quality.mode = qualitySelect.value;
        if (quality.mode === 'auto') {
          quality.tier = softwareGL ? 'low' : 'ultra';
          quality.scale = softwareGL ? 0.9 : 1;
        } else {
          quality.tier = quality.mode;
          quality.scale = 1;
        }
        quality.lowStreak = 0; quality.highStreak = 0;
        applyQuality();
        resize();
        qualitySelect.blur();
      });
    }

    /* ===== 相机与交互 ===== */
    const updateCamera = () => {
      const sp = Math.sin(orbit.phi), cp = Math.cos(orbit.phi);
      camera.position.set(
        target.x + orbit.radius * sp * Math.sin(orbit.theta),
        target.y + orbit.radius * cp,
        target.z + orbit.radius * sp * Math.cos(orbit.theta)
      );
      camera.lookAt(target);
    };
    updateCamera();

    const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
    let pointers = new Map();
    let pinchDist = 0;
    let downInfo = null;
    let selected = null, selectedKey = null;
    let fly = null;
    const raycaster = new THREE.Raycaster();
    const ndc = new THREE.Vector2();
    canvas.addEventListener('pointerdown', e => {
      if (world.active) {
        if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
        world.dragMoved = false;
        if (world.locked) { e.preventDefault(); return; }
        world.dragging = true; world.dragX = e.clientX; world.dragY = e.clientY;
        try { canvas.setPointerCapture(e.pointerId); } catch(capErr) {}
        return;
      }
      canvas.setPointerCapture(e.pointerId);
      fly = null;
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pointers.size === 1) downInfo = { x: e.clientX, y: e.clientY, t: performance.now(), moved: false };
      if (pointers.size === 2) {
        const p = Array.from(pointers.values());
        pinchDist = Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y);
      }
      orbit.vTheta = 0; orbit.vPhi = 0;
    });
    canvas.addEventListener('pointermove', e => {
      if (world.active) {
        if (world.locked) {
          world.yaw -= (e.movementX || 0) * 0.0022;
          world.pitch = clamp(world.pitch - (e.movementY || 0) * 0.0022, -1.25, 1.25);
        } else if (world.dragging) {
          const dx = e.clientX - world.dragX, dy = e.clientY - world.dragY;
          if (Math.hypot(dx, dy) > 2) world.dragMoved = true;
          world.dragX = e.clientX; world.dragY = e.clientY;
          world.yaw -= dx * 0.004;
          world.pitch = clamp(world.pitch - dy * 0.004, -1.25, 1.25);
        }
        return;
      }
      if (!pointers.has(e.pointerId)) return;
      const prev = pointers.get(e.pointerId);
      const dx = e.clientX - prev.x, dy = e.clientY - prev.y;
      if (downInfo && Math.hypot(e.clientX - downInfo.x, e.clientY - downInfo.y) > 6) downInfo.moved = true;
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pointers.size === 1) {
        orbit.theta -= dx * 0.006;
        orbit.phi = clamp(orbit.phi - dy * 0.006, 0.42, 1.32);
        orbit.vTheta = -dx * 0.12; orbit.vPhi = -dy * 0.12;
      } else if (pointers.size === 2) {
        const p = Array.from(pointers.values());
        const dist = Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y);
        if (pinchDist > 0) orbit.radius = clamp(orbit.radius * pinchDist / Math.max(1, dist), 16, 48);
        pinchDist = dist;
      }
    });
    const releasePointer = e => {
      if (world.active) { world.dragging = false; return; }
      const wasSingle = pointers.size === 1;
      pointers.delete(e.pointerId);
      if (pointers.size < 2) pinchDist = 0;
      if (wasSingle && downInfo && !downInfo.moved && performance.now() - downInfo.t < 600) pickAt(e.clientX, e.clientY);
      downInfo = null;
    };
    canvas.addEventListener('pointerup', releasePointer);
    canvas.addEventListener('pointercancel', releasePointer);
    canvas.addEventListener('wheel', e => {
      e.preventDefault(); if (world.active) return; fly = null;
      orbit.radius = clamp(orbit.radius * (1 + e.deltaY * 0.001), 16, 48);
    }, { passive: false });

    const orbitBtn = document.getElementById('twinOrbitBtn');
    const resetBtn = document.getElementById('twinResetViewBtn');
    const PRESETS = {
      overview: { theta: 0.72, phi: 1.06, radius: 28, target: [0, -1.35, 0] },
      excavator: { theta: 0.58, phi: 0.98, radius: 12.5, target: [-4.2, -3.0, 0] },
      ramp: { theta: 0.9, phi: 1.02, radius: 15, target: [6.8, -2.4, 3.2] },
      wall: { theta: 0.05, phi: 1.16, radius: 17, target: [0, -2.2, -6.3] }
    };
    const presetBtns = [...document.querySelectorAll('.twin-preset')];
    const markPreset = name => presetBtns.forEach(b => { const on = b.dataset.twinView === name; b.classList.toggle('active', on); b.setAttribute('aria-pressed', String(on)); });
    const setAuto = on => {
      orbit.auto = on;
      orbitBtn.textContent = on ? '■ 停止环绕' : '▶ 自动环绕';
      orbitBtn.classList.toggle('primary', on);
      orbitBtn.setAttribute('aria-pressed', String(on));
      if (on) { fly = null; markPreset(''); }
    };
    const setPreset = (name, instant = false) => {
      const p = PRESETS[name] || PRESETS.overview;
      setAuto(false);
      if (instant) {
        orbit.theta = p.theta; orbit.phi = p.phi; orbit.radius = p.radius;
        target.set(p.target[0], p.target[1], p.target[2]);
        orbit.vTheta = 0; orbit.vPhi = 0; fly = null; updateCamera();
      } else {
        fly = { theta: p.theta, phi: p.phi, radius: p.radius, target: new THREE.Vector3(p.target[0], p.target[1], p.target[2]) };
        orbit.vTheta = 0; orbit.vPhi = 0;
      }
      markPreset(name);
      clearSelection();
    };
    orbitBtn.addEventListener('click', () => setAuto(!orbit.auto));
    resetBtn.addEventListener('click', () => { setPreset('overview', true); clearSelection(); });
    presetBtns.forEach(b => b.addEventListener('click', () => setPreset(b.dataset.twinView)));
    window.addEventListener('keydown', e => { if (e.key === 'Escape') clearSelection(); });

    /* ===== 状态同步 ===== */
    const labels = {
      mixed: '机械交叉 + 人员侵入', cross: '机械交叉作业', intrusion: '人员进入旋转半径',
      ramp: '坡道车辆异常', sensor: '监测异常 + 违章作业',
      edge: '临边防护缺失 + 人员临边', ppe: '个人防护违章 + 机械区',
      surcharge: '坑边堆载超限 + 沉降异常', rain: '暴雨工况 + 水位骤升'
    };
    let scenario = 'mixed', night = false;
    let lastState = { risk: 64, label: '中风险', alerts: 3 };
    const world = {
      active: false, locked: false, dragging: false, dragMoved: false, dragX: 0, dragY: 0,
      keys: new Set(), yaw: 0.785, pitch: -0.18, pos: new THREE.Vector3(10.5, 1.75, 10.5),
      fly: false, vy: 0, jump: 0
    };
    function groundHeight(x, z) {
      // 东侧临时坡道：x≈1.5m（坑底 -4.2m）到 x≈11.5m（地面 0m）
      if (x > 1.5 && x < 11.5 && z > 1.8 && z < 6.2) {
        return -4.2 + clamp((x - 1.5) / 10, 0, 1) * 4.2;
      }
      const px = Math.abs(x), pz = Math.abs(z);
      if (px <= 8.5 && pz <= 6.0) return -4.2;
      if (px >= 12.0 || pz >= 8.0) return 0;
      const tx = px <= 8.5 ? 0 : (px - 8.5) / 3.5;
      const tz = pz <= 6.0 ? 0 : (pz - 6.0) / 2.0;
      return -4.2 * (1 - Math.max(tx, tz));
    }
    function setWorldHint(text){
      const hint = document.getElementById('twinWorldHint');
      if (hint) hint.textContent = text || 'WASD 移动 · Shift 加速 · 空格跳跃 · 鼠标转向 · 左键交互 · F 切换步行/飞行 · Esc 退出';
    }
    function updateWorldHud(){
      const modeBtn = document.getElementById('twinWorldModeBtn');
      const mode = document.getElementById('twinWorldMode');
      if (mode) mode.textContent = world.fly ? '飞行模式 · 自由视角' : '步行模式 · 可下坑 / 上坡道';
      if (modeBtn) modeBtn.textContent = world.fly ? '切换步行 · F' : '切换飞行 · F';
      const coord = document.getElementById('twinWorldCoord');
      if (coord) coord.textContent = `X ${world.pos.x.toFixed(1)} · Y ${world.pos.y.toFixed(1)} · Z ${world.pos.z.toFixed(1)}`;
    }
    function toggleWorldFly(force){
      if (!world.active) return;
      world.fly = typeof force === 'boolean' ? force : !world.fly;
      world.jump = 0; world.vy = 0;
      if (!world.fly) world.pos.y = groundHeight(world.pos.x, world.pos.z) + 1.75;
      updateWorldHud();
      toast(world.fly ? '飞行模式：空格/E 上升，C/Q 下降' : '步行模式：自动贴合基坑地面与东侧坡道');
    }
    const labelNow = () => labels[scenario] || labels.mixed;
    const pickPlaceholder = '点击三维场景中的挖掘机、渣土车、作业人员、坡道、支护墙或监测点，查看对象状态、关联规则与处置建议。';
    const pickSpecs = {
      excavator: {
        name: '挖掘机 EX-01', short: '挖掘机', tone: 'orange', tag: '作业中',
        rows: () => [
          ['设备状态', '回转作业中 · 警戒半径 6.5 m'],
          ['当前场景', labelNow()],
          ['关联规则', 'R1 人员进入半径 / R2 机械间距 < 5 m / R6 机械区 PPE'],
          ['风险指数', `${lastState.risk} / 100 · ${lastState.label}`]
        ],
        tip: '旋转半径内清场；与渣土车保持 5 m 以上安全距离，落实专人指挥。'
      },
      truck: {
        name: '渣土车 TR-01', short: '渣土车', tone: () => scenario === 'ramp' ? 'red' : scenario === 'cross' ? 'orange' : scenario === 'surcharge' ? 'orange' : 'green', tag: () => scenario === 'ramp' ? '坡道异常' : scenario === 'cross' ? '间距过近' : scenario === 'surcharge' ? '材料运输' : '待命中',
        rows: () => [
          ['车辆状态', scenario === 'ramp' ? '坡道行驶 · 18 km/h · 偏移 0.42 m' : scenario === 'cross' ? '与挖掘机间距 3.2 m' : scenario === 'surcharge' ? '坑边卸料 · 堆载 28 kPa / 距边 1.2 m' : '坑底待命'],
          ['当前场景', labelNow()],
          ['关联规则', scenario === 'surcharge' ? 'R7 坑边堆载超限 + 地表沉降融合' : 'R2 机械交叉 / R3 坡道坡比·车速·偏移'],
          ['风险指数', `${lastState.risk} / 100 · ${lastState.label}`]
        ],
        tip: scenario === 'ramp' ? '坡道限速 15 km/h 以下，检查横向偏移和车身倾角，必要时停止通行。' : scenario === 'surcharge' ? '立即停止坑边卸料，材料转运至距坑边 2 m 外且堆载 ≤ 20 kPa 的安全区域。' : '保持与挖掘机 5 m 以上净距，按现场指挥路线行进。'
      },
      worker: {
        name: '作业人员 P-01', short: '作业人员',
        tone: () => (scenario === 'intrusion' || scenario === 'edge' || scenario === 'ppe') ? 'red' : 'green',
        tag: () => scenario === 'edge' ? '临边危险' : scenario === 'ppe' ? 'PPE 违章' : scenario === 'intrusion' ? '危险' : '正常',
        rows: () => [
          ['人员位置', scenario === 'edge' ? '北侧坑边 · 距临边缺口 1.4 m' : '坑底作业面 · 挖掘机回转侧'],
          ['当前状态', scenario === 'intrusion' ? '位于旋转半径内 · 触发红灯' : scenario === 'edge' ? '临边作业 · 护栏缺失（＜3 m）' : scenario === 'ppe' ? '未戴安全帽 / 未穿反光背心 · 位于回转半径内' : '未进入旋转半径'],
          ['识别证据', scenario === 'ppe' ? 'no_helmet 0.94 / no_vest 0.93（演示）' : scenario === 'edge' ? 'guardrail_missing 0.93 / 人员距边 1.4 m' : '安全帽 / 反光背心 · 置信度 0.96（演示）'],
          ['关联规则', scenario === 'edge' ? 'R5 临边防护缺失 / 人员临边作业' : scenario === 'ppe' ? 'R6 个人防护违章' : 'R1 人员进入旋转半径']
        ],
        tip: scenario === 'edge' ? '立即设置硬隔离/警戒线并撤离临边人员，安全员复核护栏固定后再复工。' : scenario === 'ppe' ? '立即停机纠正：补戴安全帽、穿反光背心，人员撤出机械回转半径。' : scenario === 'intrusion' ? '立即通过对讲机通知机械操作员停止回转，人员撤离至警戒圈外。' : '保持安全距离，离开机械作业半径。'
      },
      worker2: {
        name: '监护人员 P-02', short: '监护人员', tone: 'green', tag: '正常',
        rows: () => [
          ['人员位置', '东侧围挡外 · 地面监护点'],
          ['当前状态', '安全帽 / 反光背心已识别（演示）'],
          ['职责', '机械交叉作业监护与人员清场'],
          ['关联规则', 'R1 / R2 现场复核']
        ],
        tip: '保持通道畅通，发现人员进入警戒圈立即喊停并上报。'
      },
      sensor: {
        name: '监测测点 · 轴力 / 水位 / 沉降', short: '监测测点',
        tone: () => (scenario === 'sensor' || scenario === 'rain' || scenario === 'surcharge') ? 'red' : 'orange',
        tag: () => (scenario === 'sensor' || scenario === 'rain' || scenario === 'surcharge') ? '异常' : '关注',
        rows: () => scenario === 'rain' ? [
          ['当前读数', 'SW-02 地下水位 -4.82 m'],
          ['1h 变化', '+0.62 m / 1h · 防汛线 0.45 m/h'],
          ['叠加测点', 'DB-04 沉降 21.5 mm · +2.2 mm/h'],
          ['当前状态', '暴雨工况水位骤升 · 触发 R8 防汛预警']
        ] : scenario === 'surcharge' ? [
          ['当前读数', 'DB-04 地表沉降 24.0 mm'],
          ['1h 变化', '+2.6 mm / 1h · 阈值 20 mm'],
          ['坑边条件', '堆载 28 kPa · 距坑边 1.2 m'],
          ['当前状态', '堆载—沉降融合异常 · 触发 R7 高风险']
        ] : [
          ['当前读数', scenario === 'sensor' ? '3920 kN' : '3420 kN'],
          ['1h 变化', scenario === 'sensor' ? '+11.8% / 1h · 阈值 5%' : '+8.2% / 1h · 阈值 5%'],
          ['测点位置', '北侧支护墙 · 已接入'],
          ['当前状态', scenario === 'sensor' ? '监测异常已触发融合核验' : '关注状态 · 待复核']
        ],
        tip: scenario === 'rain' ? '启动防汛应急预案：撤离坑底人员、检查排水与备用水泵、加密水位/渗漏巡查。' : scenario === 'surcharge' ? '立即停止坑边堆载并转运材料，加密沉降与支护监测，必要时卸载或加固。' : '复核轴力变化趋势，联动视频巡检和现场巡查，必要时启动加密监测。'
      },
      ramp: {
        name: '东侧临时坡道', short: '坡道', tone: () => scenario === 'ramp' ? 'orange' : 'green', tag: () => scenario === 'ramp' ? '车辆异常' : '通行正常',
        rows: () => [
          ['坡比', '1:1.25（约 23.9°）· 宽 4.2 m'],
          ['当前场景', labelNow()],
          ['监测项', '车速、横向偏移、车身倾角'],
          ['关联规则', 'R3 坡道车辆状态异常']
        ],
        tip: scenario === 'ramp' ? '降低车速、纠正横向偏移，检查坡道湿滑和车辆制动状态。' : '保持坡道畅通，限速 15 km/h。'
      },
      wall: {
        name: '深基坑支护墙', short: '支护墙', tone: 'blue', tag: '构件',
        rows: () => [
          ['结构形式', '放坡 + 喷射混凝土面层'],
          ['监测测点', '4 个轴力测点 / 12 个渗压计（演示）'],
          ['当前状态', scenario === 'sensor' ? '北侧 ZL-03 轴力异常' : '结构监测正常'],
          ['关联规则', 'R4 监测异常 + 现场违章融合']
        ],
        tip: '保持监测点在线，关注轴力、渗压和坡面裂缝变化。'
      }
    };
    function renderPick(key) {
      const spec = pickSpecs[key]; if (!spec) return;
      const tag = document.getElementById('twinPickTag');
      const body = document.getElementById('twinPickBody');
      if (tag) { tag.textContent = '已选择'; tag.className = 'tag blue'; }
      if (!body) return;
      const tone = typeof spec.tone === 'function' ? spec.tone() : spec.tone;
      const tagText = typeof spec.tag === 'function' ? spec.tag() : spec.tag;
      body.innerHTML = `<div class="pick-name"><span class="tag ${tone}">${tagText}</span><b>${spec.name}</b></div>` +
        spec.rows().map(([k, v]) => `<div class="pick-row"><span>${k}</span><b>${v}</b></div>`).join('') +
        `<p class="pick-tip"><b>处置建议：</b>${spec.tip}</p>`;
      const wp = document.getElementById('twinWorldPick');
      if (wp) { const show = world.active && selectedKey === key; wp.hidden = !show; if (show) wp.innerHTML = body.innerHTML; }
    }
    function refreshPick() { if (selectedKey) renderPick(selectedKey); }
    function clearSelection() {
      selected = null; selectedKey = null;
      if (selBox) selBox.visible = false;
      const tag = document.getElementById('twinPickTag');
      const body = document.getElementById('twinPickBody');
      if (tag) { tag.textContent = '未选择'; tag.className = 'tag'; }
      if (body) body.innerHTML = `<p class="pick-empty">${pickPlaceholder}</p>`;
      const wp = document.getElementById('twinWorldPick'); if (wp) { wp.hidden = true; wp.innerHTML = ''; }
    }
    function selectPick(key, obj) {
      if (!pickSpecs[key]) return;
      selectedKey = key; selected = obj;
      selBox.setFromObject(obj); selBox.visible = true;
      renderPick(key);
    }
    function pickAt(clientX, clientY) {
      const rect = canvas.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      ndc.x = ((clientX - rect.left) / rect.width) * 2 - 1;
      ndc.y = -((clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(ndc, camera);
      const hits = raycaster.intersectObjects(pickables, true);
      if (!hits.length) { clearSelection(); return; }
      let obj = hits[0].object;
      while (obj && !obj.userData.pick && obj.parent) obj = obj.parent;
      if (obj && obj.userData.pick) selectPick(obj.userData.pick, obj); else clearSelection();
    }
    function pickAtCenter(){
      raycaster.setFromCamera(new THREE.Vector2(0, 0), camera);
      const hits = raycaster.intersectObjects(pickables, true);
      if (!hits.length) { clearSelection(); return; }
      let obj = hits[0].object;
      while (obj && !obj.userData.pick && obj.parent) obj = obj.parent;
      if (obj && obj.userData.pick) {
        selectPick(obj.userData.pick, obj);
        if (world.active) toast('已选中：' + (pickSpecs[obj.userData.pick]?.name || obj.userData.pick));
      } else clearSelection();
    }
    canvas.addEventListener('click', e => {
      if (!world.active) return;
      if (world.locked) pickAtCenter();
      else if (!world.dragMoved) pickAt(e.clientX, e.clientY);
    });
    canvas.addEventListener('dblclick', () => { if (!world.active) enterWorld(); });
    const pickMap = { excavator, truck, worker, worker2, sensor: sensorBeacon, ramp: rampGroup };
    window.addEventListener('pit-twin-select', e => {
      const key = e.detail && e.detail.key;
      if (!key) { clearSelection(); return; }
      const obj = pickMap[key];
      if (obj) selectPick(key, obj);
    });
    function applyNight() {
      scene.background = night ? (bgNight || new THREE.Color(0x0a141a)) : (bgDay || new THREE.Color(0xd8cbb6));
      scene.fog.color.copy(night ? fogNight : fogDay);
      hemi.intensity = night ? 0.3 : 1.1;
      sun.intensity = night ? 0.25 : 2.0;
      fill.intensity = night ? 0.14 : 0.42;
      nightGroup.visible = night;
      nightGroup.children.forEach(c => { if (c.isPointLight) c.intensity = 18; });
      currentNightFlag = night;
      const p = currentPreset();
      const chosenEnv = night ? (envNightTex || envDayTex) : (envDayTex || envNightTex);
      if (chosenEnv) setEnvironment(chosenEnv);
      renderer.toneMappingExposure = night ? 0.99 : p.exposure;
      envMats.forEach(m => { m.envMapIntensity = night ? Math.max(0.14, p.env * 0.34) : p.env; });
      const tag = document.getElementById('twinModeTag');
      if (tag) tag.textContent = night ? '夜间 · 现场照明' : '日间 · PBR 实景';
      updateQualityText();
    }

    const targets = {
      truck: new THREE.Vector3(6.5, -4.2, -3.2),
      worker: new THREE.Vector3(-0.2, -4.2, 1.8),
      ringColor: 0xff922b, showLine: false, showHalo: false, showSensor: false
    };
    function applyScenario(sc) {
      scenario = sc;
      if (sc === 'intrusion') {
        targets.worker.set(-1.8, -4.2, 0.8);
        targets.truck.set(7.2, -4.2, -3.4);
        targets.ringColor = 0xff4d4f; targets.showLine = false; targets.showHalo = true; targets.showSensor = false;
      } else if (sc === 'cross') {
        targets.worker.set(-7.4, -4.2, 3.4);
        targets.truck.set(1.1, -4.2, 1.25);
        targets.ringColor = 0xff922b; targets.showLine = true; targets.showHalo = false; targets.showSensor = false;
      } else if (sc === 'ramp') {
        targets.worker.set(-7.4, -4.2, 2.4);
        targets.truck.set(2.5, -4.2, 4);
        targets.ringColor = 0xffb04a; targets.showLine = false; targets.showHalo = false; targets.showSensor = false;
      } else if (sc === 'sensor') {
        targets.worker.set(-7.4, -4.2, 2.4);
        targets.truck.set(6.5, -4.2, -3.2);
        targets.ringColor = 0xff922b; targets.showLine = false; targets.showHalo = false; targets.showSensor = true;
      } else if (sc === 'edge') {
        // 人员站上北侧坑边，旁边就是护栏缺口（R5 人员临边作业）
        targets.worker.set(1.4, 0.0, -8.0);
        targets.truck.set(6.5, -4.2, -3.2);
        targets.ringColor = 0xff4d4f; targets.showLine = false; targets.showHalo = true; targets.showSensor = false;
      } else if (sc === 'ppe') {
        // 人员进入挖掘机回转半径，未戴安全帽/未穿反光背心（R6）
        targets.worker.set(-1.8, -4.2, 0.8);
        targets.truck.set(6.5, -4.2, -3.2);
        targets.ringColor = 0xff4d4f; targets.showLine = false; targets.showHalo = true; targets.showSensor = false;
      } else if (sc === 'surcharge') {
        // 材料堆载紧贴南侧坑边，沉降异常（R7）
        targets.worker.set(-7.4, 0.0, 10.2);
        targets.truck.set(6.5, -4.2, -3.2);
        targets.ringColor = 0xff6b3d; targets.showLine = false; targets.showHalo = false; targets.showSensor = false;
      } else if (sc === 'rain') {
        // 暴雨工况：雨幕 + 坑底积水扩大，人员撤至地面（R8）
        targets.worker.set(-7.4, 0.0, 10.2);
        targets.truck.set(6.5, -4.2, -3.2);
        targets.ringColor = 0x4dabf7; targets.showLine = false; targets.showHalo = false; targets.showSensor = true;
      } else {
        targets.worker.set(-0.2, -4.2, 1.8);
        targets.truck.set(6.5, -4.2, -3.2);
        targets.ringColor = 0xff922b; targets.showLine = false; targets.showHalo = false; targets.showSensor = false;
      }
      ringMat.color.setHex(targets.ringColor); ringFillMat.color.setHex(targets.ringColor);
      dangerHalo.visible = targets.showHalo;
      hazardLine.visible = targets.showLine;
      sensorBeacon.visible = targets.showSensor;
      edgeMarker.visible = sc === 'edge';
      surchargeMarker.visible = sc === 'surcharge';
      ppeBeacon.visible = sc === 'ppe';
      ppeLabel.visible = sc === 'ppe';
      rainLabel.visible = sc === 'rain';
      rainSystem.visible = sc === 'rain';
      // R5：北侧护栏缺口段立柱与两道横杆真实打开，其他场景恢复完整围栏
      if (northGapPost) northGapPost.visible = sc !== 'edge';
      fenceGapParts.forEach(part => { part.visible = sc !== 'edge'; });
      // R6：PPE 违章场景下人员模型安全帽（yellow）与反光背心（orange）真实隐藏
      workerGear.helmet.forEach(m => { m.visible = sc !== 'ppe'; });
      workerGear.vest.forEach(m => { m.visible = sc !== 'ppe'; });
      const wet = sc === 'rain';
      puddleWetScale = wet ? 1.42 : 1.0;
      puddleMat.opacity = wet ? 0.82 : 0.58;
      soilMat.roughness = wet ? 0.52 : (soilR ? 1.0 : 0.96);
      soilMat.color.setHex(wet ? 0x8f8170 : (soilTex ? 0xffffff : 0xc7a87f));
      concreteMat.roughness = wet ? 0.56 : 0.86;
      const sl = document.getElementById('twinScenarioLabel');
      if (sl) sl.textContent = `场景：${labels[sc] || labels.mixed}`;
      const tm = document.getElementById('twinMode');
      if (tm) tm.textContent = labels[sc] || labels.mixed;
    }

    function syncUI(d = {}) {
      const risk = d.risk ?? 64, label = d.label ?? '中风险', alerts = d.alerts ?? 3;
      lastState = { risk, label, alerts };
      const tr = document.getElementById('twinRisk'); if (tr) tr.textContent = `${risk} / 100`;
      const tag = document.getElementById('twinRiskTag');
      if (tag) {
        tag.textContent = label;
        tag.className = 'tag ' + (risk >= 75 ? 'red' : risk >= 55 ? 'orange' : 'green');
      }
      const ta = document.getElementById('twinAlerts'); if (ta) ta.textContent = `${alerts} 条`;
      if (d.scenario) applyScenario(d.scenario);
      if (typeof d.night === 'boolean') { night = d.night; applyNight(); }
      refreshPick();
    }
    /* ===== 3D 世界：全屏步行 / 飞行 + 自由交互，场景动画持续运行 ===== */
    const viewEl = document.getElementById('view-twin');
    function lockWorldPointer(){
      if (!world.active) return;
      try { const p = canvas.requestPointerLock?.(); if (p && p.catch) p.catch(() => {}); } catch(lockErr) {}
    }
    function enterWorld(){
      if (world.active) return;
      setAuto(false);
      world.active = true; world.locked = false; world.dragging = false; world.keys.clear();
      world.fly = false; world.jump = 0; world.vy = 0;
      world.pos.set(3.5, groundHeight(3.5, 10.5) + 1.75, 10.5);
      world.yaw = 0.36; world.pitch = -0.19;
      viewEl.classList.add('twin-immersive');
      document.body.classList.add('twin-world-open');
      clearSelection();
      setWorldHint('WASD 移动 · Shift 加速 · 空格跳跃 · 鼠标转向 · 左键交互 · F 飞行 · G 踢道具 · R 重置道具 · Esc 退出');
      updateWorldHud();
      resize();
      requestAnimationFrame(() => { resize(); updateCamera(); });
      if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
      setTimeout(() => { resize(); try { const p = viewEl.requestFullscreen?.(); if (p && p.catch) p.catch(() => {}); } catch(fsErr) {} lockWorldPointer(); }, 60);
      toast('已进入 3D 世界：WASD 移动，鼠标转向，左键查看设备，Esc 退出');
    }
    function exitWorld(){
      if (!world.active) return;
      world.active = false; world.locked = false; world.dragging = false; world.keys.clear(); world.fly = false;
      viewEl.classList.remove('twin-immersive');
      document.body.classList.remove('twin-world-open');
      const wp = document.getElementById('twinWorldPick'); if (wp) { wp.hidden = true; wp.innerHTML = ''; }
      if (document.pointerLockElement === canvas) { try { document.exitPointerLock?.(); } catch(lockErr) {} }
      if (document.fullscreenElement) { try { const p = document.exitFullscreen?.(); if (p && p.catch) p.catch(() => {}); } catch(fsErr) {} }
      setPreset('overview', true);
      resize();
      toast('已退出 3D 世界，返回全景视角');
    }
    document.getElementById('twinWorldBtn')?.addEventListener('click', enterWorld);
    document.getElementById('twinWorldExitBtn')?.addEventListener('click', exitWorld);
    document.getElementById('twinWorldModeBtn')?.addEventListener('click', () => toggleWorldFly());
    document.getElementById('twinWorldKickBtn')?.addEventListener('click', kickPhysics);
    document.getElementById('twinWorldResetPropsBtn')?.addEventListener('click', resetPhysicsProps);
    document.getElementById('twinWorldResetBtn')?.addEventListener('click', () => {
      if (!world.active) return;
      world.pos.set(3.5, groundHeight(3.5, 10.5) + 1.75, 10.5);
      world.yaw = 0.36; world.pitch = -0.19; world.fly = false; world.jump = 0; world.vy = 0;
      updateWorldHud(); setWorldHint('已回到入口 · WASD 移动 · 鼠标转向 · 左键交互 · Esc 退出');
    });
    document.addEventListener('pointerlockchange', () => {
      world.locked = document.pointerLockElement === canvas;
      if (world.active) {
        setWorldHint(world.locked
          ? '鼠标已锁定 · 左键查看设备 · Esc 释放鼠标 / 退出全屏'
          : '点击画面可交互 · 拖拽转向 · 双击画面重新锁定鼠标 · WASD 移动');
      }
    });
    document.addEventListener('fullscreenchange', () => {
      if (world.active && !document.fullscreenElement) exitWorld();
    });
    window.addEventListener('keydown', e => {
      const tag = (e.target && e.target.tagName || '').toUpperCase();
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (e.code === 'Escape' && world.active) { e.preventDefault(); exitWorld(); return; }
      if (e.code === 'KeyF' && world.active) { e.preventDefault(); toggleWorldFly(); return; }
      if (!world.active) return;
      if (e.code === 'KeyG') { e.preventDefault(); kickPhysics(); return; }
      if (e.code === 'KeyR') { e.preventDefault(); resetPhysicsProps(); return; }
      if (document.activeElement && document.activeElement.tagName === 'BUTTON' && document.activeElement.blur) document.activeElement.blur();
      if (['KeyW','KeyA','KeyS','KeyD','ArrowUp','ArrowDown','ArrowLeft','ArrowRight','ShiftLeft','ShiftRight','Space','KeyC','KeyQ','KeyE'].includes(e.code)) {
        world.keys.add(e.code); e.preventDefault();
      }
    });
    window.addEventListener('keyup', e => { if (world.keys.has(e.code)) { world.keys.delete(e.code); if (world.active) e.preventDefault(); } });
    window.addEventListener('blur', () => world.keys.clear());
    document.querySelectorAll('.tw-pad [data-world-key]').forEach(btn => {
      const code = btn.dataset.worldKey;
      const down = e => { e.preventDefault(); if (!world.active) return; world.keys.add(code); btn.classList.add('pressing'); };
      const up = e => { e.preventDefault(); world.keys.delete(code); btn.classList.remove('pressing'); };
      btn.addEventListener('pointerdown', down);
      btn.addEventListener('pointerup', up);
      btn.addEventListener('pointercancel', up);
      btn.addEventListener('pointerleave', up);
    });
    document.querySelectorAll('.tw-pad [data-world-toggle="fly"]').forEach(btn => btn.addEventListener('click', () => toggleWorldFly()));
    canvas.addEventListener('dblclick', () => { if (world.active && !world.locked) lockWorldPointer(); });

    scene.traverse(o => {
      if (!o.isMesh || !o.material) return;
      (Array.isArray(o.material) ? o.material : [o.material]).forEach(m => {
        if (m && (m.isMeshStandardMaterial || m.isMeshPhysicalMaterial)) envMats.add(m);
      });
    });

    window.addEventListener('pit-state', e => syncUI(e.detail || {}));
    applyScenario(document.documentElement.dataset.scenario || 'mixed');
    night = document.documentElement.dataset.night === '1';
    applyNight();
    applyQuality();
    syncUI({ risk: parseInt(document.getElementById('riskBig')?.textContent || '64', 10) || 64, label: document.getElementById('riskLevel')?.textContent || '中风险', alerts: document.querySelectorAll('#overviewAlerts .alert-card:not(.closed)').length || 3 });
    markPreset('overview');

    /* ===== 动画循环 ===== */
    let active = document.getElementById('view-twin')?.classList.contains('active') || false;
    window.addEventListener('pit-view', e => {
      active = e.detail === 'twin';
      if (active) { resize(); last = performance.now(); }
    });
    function resize() {
      const w = stage.clientWidth, h = stage.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    }
    new ResizeObserver(resize).observe(stage);
    window.addEventListener('resize', resize);

    const clock = { last: performance.now(), fpsAccum: 0, frames: 0 };
    let last = performance.now();
    const tmpPos = new THREE.Vector3();
    function animate(now) {
      requestAnimationFrame(animate);
      const dt = Math.min(0.1, (now - (last || now)) / 1000);
      last = now;
      if (!active && !world.active) return;
      const t = now / 1000;

      if (world.active) {
        const cp = Math.cos(world.pitch);
        const fwd = new THREE.Vector3(-Math.sin(world.yaw) * cp, world.fly ? Math.sin(world.pitch) : 0, -Math.cos(world.yaw) * cp);
        if (!world.fly) fwd.y = 0;
        fwd.normalize();
        const right = new THREE.Vector3().crossVectors(fwd, new THREE.Vector3(0, 1, 0)).normalize();
        const k = world.keys;
        let mf = 0, mr = 0;
        if (k.has('KeyW') || k.has('ArrowUp')) mf += 1;
        if (k.has('KeyS') || k.has('ArrowDown')) mf -= 1;
        if (k.has('KeyD') || k.has('ArrowRight')) mr += 1;
        if (k.has('KeyA') || k.has('ArrowLeft')) mr -= 1;
        const sprint = k.has('ShiftLeft') || k.has('ShiftRight');
        if (world.fly) {
          const sp = (sprint ? 16 : 8) * dt;
          world.pos.addScaledVector(fwd, mf * sp).addScaledVector(right, mr * sp);
          if (k.has('Space') || k.has('KeyE')) world.pos.y += sp;
          if (k.has('KeyC') || k.has('KeyQ')) world.pos.y -= sp;
          world.pos.y = clamp(world.pos.y, -3.95, 30);
        } else {
          const sp = (sprint ? 8.6 : 4.4) * dt;
          const move = new THREE.Vector3().addScaledVector(fwd, mf).addScaledVector(right, mr);
          if (move.lengthSq() > 0) move.normalize().multiplyScalar(sp);
          world.pos.x += move.x; world.pos.z += move.z;
          const ground = groundHeight(world.pos.x, world.pos.z);
          if (k.has('Space') && world.jump <= 0.001 && Math.abs(world.pos.y - (ground + 1.75)) < 0.3) world.vy = 4.4;
          world.vy -= 11.5 * dt;
          world.jump = Math.max(0, world.jump + world.vy * dt);
          if (world.jump <= 0) { world.jump = 0; world.vy = 0; }
          world.pos.y = ground + 1.75 + world.jump;
        }
        world.pos.x = clamp(world.pos.x, -21, 21);
        world.pos.z = clamp(world.pos.z, -16, 16);
        if (!world.fly && world.jump === 0) world.pos.y = groundHeight(world.pos.x, world.pos.z) + 1.75;
        camera.position.copy(world.pos);
        const look = new THREE.Vector3(-Math.sin(world.yaw) * cp, Math.sin(world.pitch), -Math.cos(world.yaw) * cp);
        camera.lookAt(tmpPos.copy(world.pos).add(look));
        if ((clock.frames % 3) === 0) updateWorldHud();
      } else if (fly) {
        const k = 1 - Math.exp(-4.2 * dt);
        orbit.theta += (fly.theta - orbit.theta) * k;
        orbit.phi += (fly.phi - orbit.phi) * k;
        orbit.radius += (fly.radius - orbit.radius) * k;
        target.lerp(fly.target, k);
        orbit.vTheta = 0; orbit.vPhi = 0;
        if (Math.abs(fly.theta - orbit.theta) < 0.002 && Math.abs(fly.phi - orbit.phi) < 0.002 && Math.abs(fly.radius - orbit.radius) < 0.05 && target.distanceToSquared(fly.target) < 0.001) {
          orbit.theta = fly.theta; orbit.phi = fly.phi; orbit.radius = fly.radius; target.copy(fly.target); fly = null;
        }
        updateCamera();
      } else if (!pointers.size) {
        orbit.theta += orbit.vTheta * dt;
        orbit.phi = clamp(orbit.phi + orbit.vPhi * dt, 0.42, 1.32);
        orbit.vTheta *= Math.exp(-4.5 * dt);
        orbit.vPhi *= Math.exp(-4.5 * dt);
        if (orbit.auto) orbit.theta += 0.16 * dt;
        updateCamera();
      }

      // 塔吊缓慢回转与航空灯闪烁
      if (typeof craneSlew !== 'undefined') craneSlew.rotation.y = -0.62 + Math.sin(t * 0.075) * 0.16;
      if (typeof craneBeacon !== 'undefined') craneBeacon.material.color.setHex((Math.sin(t * 2.4) > 0.55) ? 0xff4d4f : 0x4a1515);
      // 吊钩阻尼单摆（风载 + 塔吊回转激励）：小角度非线性恢复力 + 空气阻尼
      if (typeof hookState !== 'undefined') {
        const gAcc = 9.82, len = 5.6, damp = 0.55;
        const windX = Math.sin(t * 1.55) * 0.075 + Math.sin(t * 0.63 + 1.1) * 0.04;
        const windZ = Math.cos(t * 1.27) * 0.06 + Math.sin(t * 0.81) * 0.03;
        hookState.vx += (-(gAcc / len) * Math.sin(hookState.ax) - damp * hookState.vx + windX * 0.22) * dt;
        hookState.vz += (-(gAcc / len) * Math.sin(hookState.az) - damp * hookState.vz + windZ * 0.22) * dt;
        hookState.ax = clamp(hookState.ax + hookState.vx * dt, -0.26, 0.26);
        hookState.az = clamp(hookState.az + hookState.vz * dt, -0.26, 0.26);
        hookPivot.rotation.z = hookState.ax;
        hookPivot.rotation.x = hookState.az;
      }
      // excavator boom animation (procedural fallback)
      boomPivot.rotation.z = 0.5 + Math.sin(t * 1.25) * 0.12;
      armPivot.rotation.z = -1.38 + Math.sin(t * 1.25 + 0.5) * 0.1;
      beacon.material.color.setHex((Math.sin(t * 5) > 0) ? 0xff4d4f : 0x5c1919);
      // glTF excavator joint animation (local X hinges; local Y slewing ring)
      if (gltfExcAnim) {
        const ga = gltfExcAnim;
        if (ga.upper) ga.upper.rotation.y = ga.upperY + Math.sin(t * 0.55) * 0.12;
        if (ga.boom) ga.boom.rotation.x = ga.boomX + Math.sin(t * 1.25) * 0.06;
        if (ga.arm) ga.arm.rotation.x = ga.armX + Math.sin(t * 1.25 + 0.5) * 0.08;
        if (ga.bucket) ga.bucket.rotation.x = ga.bucketX + Math.sin(t * 1.25 + 1.1) * 0.10;
      }

      // truck movement
      if (scenario === 'ramp') {
        const p = 0.42 + Math.sin(t * 0.55) * 0.3;
        truck.position.set(2.5 + p * 9.5, -4.2 + p * 4.2 + 0.02, 4);
        truck.rotation.z += (rampAngle - truck.rotation.z) * Math.min(1, dt * 6);
      } else {
        truck.position.lerp(targets.truck, Math.min(1, dt * 3.8));
        truck.rotation.z += (0 - truck.rotation.z) * Math.min(1, dt * 6);
      }
      // 车辆悬架：坡道行驶时轻微俯仰与颠簸（弹簧-阻尼衰减的简化视觉模型）
      const suspAmp = scenario === 'ramp' ? 0.022 : 0.007;
      truck.position.y += Math.sin(t * (scenario === 'ramp' ? 8.2 : 4.1)) * suspAmp;
      truck.rotation.x = Math.sin(t * (scenario === 'ramp' ? 6.8 : 4.1) + 0.6) * (scenario === 'ramp' ? 0.012 : 0.004);
      wheelGroups.forEach((w, i) => { if (scenario !== 'ramp') w.rotation.y += dt * 4.2; else w.rotation.y += dt * 5.5; });
      if (gltfWheels.length) gltfWheels.forEach(w => { w.rotation.x -= dt * (scenario === 'ramp' ? 5.5 : 4.2); });

      // worker movement
      worker.position.lerp(targets.worker, Math.min(1, dt * 4));
      worker.position.y = targets.worker.y + Math.sin(t * 4.4) * 0.035;
      worker2.position.y = Math.sin(t * 3.2) * 0.02;
      if (targets.showHalo) {
        dangerHalo.scale.setScalar(1 + Math.sin(t * 6) * 0.08);
        dangerHalo.material.opacity = 0.65 + Math.sin(t * 6) * 0.25;
      }
      if (ppeBeacon.visible) {
        ppeBeacon.rotation.y = t * 2.4;
        ppeBeacon.position.y = 2.55 + Math.sin(t * 3.2) * 0.12;
        ppeDiamond.rotation.x = t * 1.4;
      }
      if (edgeMarker.visible) {
        edgeRingMat.opacity = 0.62 + Math.sin(t * 4.2) * 0.25;
        gapPlaneMat.opacity = 0.2 + Math.sin(t * 4.2 + 0.8) * 0.1;
        gapCone.rotation.y += dt * 1.4;
      }
      if (surchargeMarker.visible) {
        const s = 1 + Math.sin(t * 3.6) * 0.035;
        surchargeRing.scale.setScalar(s);
        surchargeRingMat.opacity = 0.62 + Math.sin(t * 3.6) * 0.24;
        surchargeZoneMat.opacity = 0.17 + Math.sin(t * 3.6) * 0.07;
        surchargeArrow.position.y = 2.3 + Math.sin(t * 3.6) * 0.16;
      }
      if (rainSystem.visible) {
        for (let i = 0; i < rainCount; i++) {
          const d = rainDrops[i];
          d.y -= d.speed * dt; d.x -= dt * 2.2;
          if (d.y < -4.2) { d.y = 11 + Math.random() * 4; d.x = -15 + Math.random() * 30; d.z = -11 + Math.random() * 22; }
          const o = i * 6;
          rainPositions[o] = d.x; rainPositions[o + 1] = d.y; rainPositions[o + 2] = d.z;
          rainPositions[o + 3] = d.x + 0.07; rainPositions[o + 4] = d.y - d.len; rainPositions[o + 5] = d.z;
        }
        rainGeo.attributes.position.needsUpdate = true;
      }

      // warning ring pulse
      const pulse = 1 + Math.sin(t * 3.2) * 0.025;
      ring.scale.setScalar(pulse);
      ringMat.opacity = 0.42 + Math.sin(t * 3.2) * 0.17;
      ringFillMat.opacity = 0.04 + Math.sin(t * 3.2) * 0.025;

      // hazard line between excavator and truck
      if (hazardLine.visible) {
        const pos = lineGeom.attributes.position.array;
        pos[0] = excavator.position.x; pos[1] = excavator.position.y + 2.0; pos[2] = excavator.position.z;
        pos[3] = truck.position.x; pos[4] = truck.position.y + 1.9; pos[5] = truck.position.z;
        lineGeom.attributes.position.needsUpdate = true;
      }
      if (sensorBeacon.visible) {
        const s = 1 + Math.sin(t * 4.8) * 0.2;
        beaconBall.scale.setScalar(s);
        beaconHalo.scale.setScalar(1 + Math.sin(t * 4.8) * 0.35);
      }

      // dust particle physics (rising + gravity)
      const pos = dustGeo.attributes.position.array;
      for (let i = 0; i < dustCount; i++) {
        pos[i * 3] += dustVel[i * 3] * dt;
        pos[i * 3 + 1] += dustVel[i * 3 + 1] * dt;
        pos[i * 3 + 2] += dustVel[i * 3 + 2] * dt;
        dustVel[i * 3 + 1] -= 0.1 * dt;
        if (pos[i * 3 + 1] > 1.2 || pos[i * 3 + 1] < -4.15) {
          pos[i * 3] = -12 + Math.random() * 24;
          pos[i * 3 + 1] = -4 + Math.random() * 1.2;
          pos[i * 3 + 2] = -8 + Math.random() * 16;
          dustVel[i * 3 + 1] = 0.16 + Math.random() * 0.3;
        }
      }
      dustGeo.attributes.position.needsUpdate = true;

      // puddle shimmer（暴雨场景扩大积水范围）
      puddle.rotation.z = t * 0.05;
      puddle.scale.setScalar(puddleWetScale + Math.sin(t * 0.9) * 0.015);

      // 刚体物理世界：玩家胶囊推动交通锥/油桶，重力、碰撞、摩擦与翻倒
      if (physics) {
        const pb = physics.playerBody;
        if (world.active) {
          const ty = world.pos.y - 1.30;
          if (pb.position.y < -40) {
            pb.position.set(world.pos.x, ty, world.pos.z);
            pb.velocity.set(0, 0, 0);
          } else {
            const invDt = 1 / Math.max(dt, 0.001);
            pb.velocity.set((world.pos.x - pb.position.x) * invDt, (ty - pb.position.y) * invDt, (world.pos.z - pb.position.z) * invDt);
            pb.position.set(world.pos.x, ty, world.pos.z);
          }
        } else {
          pb.position.set(0, -60, 0); pb.velocity.set(0, 0, 0);
        }
        physics.world.step(1 / 60, Math.min(dt, 0.05), 4);
        for (const pr of physicsProps) {
          if (pr.body.position.y < -7 || Math.abs(pr.body.position.x) > 32 || Math.abs(pr.body.position.z) > 32) {
            pr.body.position.set(pr.home.x, pr.home.y, pr.home.z);
            pr.body.velocity.set(0, 0, 0); pr.body.angularVelocity.set(0, 0, 0);
            pr.body.quaternion.set(0, 0, 0, 1);
          }
          pr.mesh.position.copy(pr.body.position);
          pr.mesh.quaternion.copy(pr.body.quaternion);
        }
      }

      if (selected) selBox.setFromObject(selected);
      renderer.render(scene, camera);
      if (!stage.classList.contains('loaded')) stage.classList.add('loaded');
      // lightweight fps readout
      clock.frames++;
      clock.fpsAccum += dt;
      if (clock.frames >= 30) {
        const fps = Math.round(clock.frames / Math.max(0.001, clock.fpsAccum));
        quality.fps = fps;
        const p = currentPreset();
        const perf = document.getElementById('twinPerf');
        if (perf) perf.textContent = `${p.label} · ${fps} FPS · ${softwareGL ? 'SW' : gpuShort}`;
        const wf = document.getElementById('twinWorldFps'); if (wf) wf.textContent = `${fps} FPS`;
        if (quality.mode === 'auto') {
          if (fps < 26) {
            quality.lowStreak++; quality.highStreak = 0;
            if (quality.lowStreak >= 2) {
              quality.lowStreak = 0;
              if (quality.scale > 0.62) {
                quality.scale = Math.max(0.62, quality.scale - 0.08);
                applyRendererScale(); updateQualityText();
              } else {
                const order = ['ultra', 'high', 'balanced', 'low'];
                const idx = order.indexOf(quality.tier);
                if (idx >= 0 && idx < order.length - 1) { quality.tier = order[idx + 1]; quality.scale = 0.9; applyQuality(); }
              }
            }
          } else if (fps > 50) {
            quality.highStreak++; quality.lowStreak = 0;
            if (quality.highStreak >= 3) {
              quality.highStreak = 0;
              if (quality.scale < 1) { quality.scale = Math.min(1, quality.scale + 0.05); applyRendererScale(); updateQualityText(); }
            }
          } else { quality.lowStreak = 0; quality.highStreak = 0; }
        }
        clock.frames = 0; clock.fpsAccum = 0;
      }
    }
    resize();
    requestAnimationFrame(animate);
  }
})();
