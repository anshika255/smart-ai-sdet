import { test, expect, request as playwrightRequest } from '@playwright/test';

const cases: Array<{id:string; title:string; run:(api:any)=>Promise<void>}> = [
{id:'API001',title:'List products returns 200',run:async a=>{const r=await a.get('/products');expect(r.status()).toBe(200);}},
{id:'API002',title:'Products response contains products array',run:async a=>{const d=await (await a.get('/products')).json();expect(Array.isArray(d.products)).toBeTruthy();}},
{id:'API003',title:'Products response contains pagination total',run:async a=>{const d=await (await a.get('/products')).json();expect(d.total).toBeGreaterThan(0);}},
{id:'API004',title:'Get product by valid ID',run:async a=>{const r=await a.get('/products/1');expect(r.status()).toBe(200);expect((await r.json()).id).toBe(1);}},
{id:'API005',title:'Product has title',run:async a=>{const d=await (await a.get('/products/1')).json();expect(d.title).toBeTruthy();}},
{id:'API006',title:'Product has positive price',run:async a=>{const d=await (await a.get('/products/1')).json();expect(d.price).toBeGreaterThan(0);}},
{id:'API007',title:'Product has rating',run:async a=>{const d=await (await a.get('/products/1')).json();expect(d.rating).toBeGreaterThanOrEqual(0);}},
{id:'API008',title:'Product has category',run:async a=>{const d=await (await a.get('/products/1')).json();expect(d.category).toBeTruthy();}},
{id:'API009',title:'Product has images array',run:async a=>{const d=await (await a.get('/products/1')).json();expect(Array.isArray(d.images)).toBeTruthy();}},
{id:'API010',title:'Search products returns matching result collection',run:async a=>{const d=await (await a.get('/products/search?q=phone')).json();expect(Array.isArray(d.products)).toBeTruthy();}},
{id:'API011',title:'Product category list is non-empty',run:async a=>{const d=await (await a.get('/products/categories')).json();expect(d.length).toBeGreaterThan(0);}},
{id:'API012',title:'Products pagination limit is respected',run:async a=>{const d=await (await a.get('/products?limit=5')).json();expect(d.products.length).toBeLessThanOrEqual(5);}},
{id:'API013',title:'Products skip pagination returns skip value',run:async a=>{const d=await (await a.get('/products?limit=5&skip=5')).json();expect(d.skip).toBe(5);}},
{id:'API014',title:'Invalid product ID returns not found',run:async a=>{const r=await a.get('/products/999999');expect(r.status()).toBe(404);}},
{id:'API015',title:'List users returns 200',run:async a=>{const r=await a.get('/users');expect(r.status()).toBe(200);}},
{id:'API016',title:'Users response contains users array',run:async a=>{const d=await (await a.get('/users')).json();expect(Array.isArray(d.users)).toBeTruthy();}},
{id:'API017',title:'Get user by ID returns matching ID',run:async a=>{const d=await (await a.get('/users/1')).json();expect(d.id).toBe(1);}},
{id:'API018',title:'User has valid email-like value',run:async a=>{const d=await (await a.get('/users/1')).json();expect(d.email).toContain('@');}},
{id:'API019',title:'User has first and last name',run:async a=>{const d=await (await a.get('/users/1')).json();expect(d.firstName).toBeTruthy();expect(d.lastName).toBeTruthy();}},
{id:'API020',title:'User has address object',run:async a=>{const d=await (await a.get('/users/1')).json();expect(d.address).toBeTruthy();}},
{id:'API021',title:'Search users returns collection',run:async a=>{const d=await (await a.get('/users/search?q=John')).json();expect(Array.isArray(d.users)).toBeTruthy();}},
{id:'API022',title:'Users pagination limit works',run:async a=>{const d=await (await a.get('/users?limit=3')).json();expect(d.users.length).toBeLessThanOrEqual(3);}},
{id:'API023',title:'Invalid user ID returns not found',run:async a=>{const r=await a.get('/users/999999');expect(r.status()).toBe(404);}},
{id:'API024',title:'List posts returns 200',run:async a=>{const r=await a.get('/posts');expect(r.status()).toBe(200);}},
{id:'API025',title:'Posts response contains posts array',run:async a=>{const d=await (await a.get('/posts')).json();expect(Array.isArray(d.posts)).toBeTruthy();}},
{id:'API026',title:'Get post by ID returns matching ID',run:async a=>{const d=await (await a.get('/posts/1')).json();expect(d.id).toBe(1);}},
{id:'API027',title:'Post has title and body',run:async a=>{const d=await (await a.get('/posts/1')).json();expect(d.title).toBeTruthy();expect(d.body).toBeTruthy();}},
{id:'API028',title:'Post comments endpoint returns comments',run:async a=>{const d=await (await a.get('/posts/1/comments')).json();expect(Array.isArray(d.comments)).toBeTruthy();}},
{id:'API029',title:'List comments returns 200',run:async a=>{const r=await a.get('/comments');expect(r.status()).toBe(200);}},
{id:'API030',title:'Comments contain email field',run:async a=>{const d=await (await a.get('/comments')).json();expect(d.comments[0].email).toContain('@');}},
{id:'API031',title:'List todos returns 200',run:async a=>{const r=await a.get('/todos');expect(r.status()).toBe(200);}},
{id:'API032',title:'Todos contain completed boolean',run:async a=>{const d=await (await a.get('/todos')).json();expect(typeof d.todos[0].completed).toBe('boolean');}},
{id:'API033',title:'Get todo by ID returns matching ID',run:async a=>{const d=await (await a.get('/todos/1')).json();expect(d.id).toBe(1);}},
{id:'API034',title:'List carts returns 200',run:async a=>{const r=await a.get('/carts');expect(r.status()).toBe(200);}},
{id:'API035',title:'Cart has products array',run:async a=>{const d=await (await a.get('/carts/1')).json();expect(Array.isArray(d.products)).toBeTruthy();}},
{id:'API036',title:'List recipes returns 200',run:async a=>{const r=await a.get('/recipes');expect(r.status()).toBe(200);}},
{id:'API037',title:'Recipe has ingredients array',run:async a=>{const d=await (await a.get('/recipes/1')).json();expect(Array.isArray(d.ingredients)).toBeTruthy();}},
{id:'API038',title:'List quotes returns 200',run:async a=>{const r=await a.get('/quotes');expect(r.status()).toBe(200);}},
{id:'API039',title:'Quote has quote text',run:async a=>{const d=await (await a.get('/quotes/1')).json();expect(d.quote).toBeTruthy();}},
{id:'API040',title:'List posts pagination works',run:async a=>{const d=await (await a.get('/posts?limit=4')).json();expect(d.posts.length).toBeLessThanOrEqual(4);}},
{id:'API041',title:'Create product accepts valid JSON',run:async a=>{const r=await a.post('/products/add',{data:{title:'Automation Test Product',price:19.99}});expect(r.status()).toBe(201);expect((await r.json()).title).toBe('Automation Test Product');}},
{id:'API042',title:'Create product returns generated ID',run:async a=>{const d=await (await a.post('/products/add',{data:{title:'Generated Product'}})).json();expect(d.id).toBeGreaterThan(0);}},
{id:'API043',title:'Update product returns submitted title',run:async a=>{const d=await (await a.put('/products/1',{data:{title:'Updated by automation'}})).json();expect(d.title).toBe('Updated by automation');}},
{id:'API044',title:'Patch product updates price',run:async a=>{const d=await (await a.patch('/products/1',{data:{price:123}})).json();expect(d.price).toBe(123);}},
{id:'API045',title:'Delete product returns deleted flag',run:async a=>{const d=await (await a.delete('/products/1')).json();expect(d.isDeleted).toBe(true);}},
{id:'API046',title:'Create post accepts title and body',run:async a=>{const d=await (await a.post('/posts/add',{data:{title:'API automation',body:'Created in test',userId:1}})).json();expect(d.title).toBe('API automation');}},
{id:'API047',title:'Update post returns updated title',run:async a=>{const d=await (await a.put('/posts/1',{data:{title:'Updated post'}})).json();expect(d.title).toBe('Updated post');}},
{id:'API048',title:'Delete post returns deleted flag',run:async a=>{const d=await (await a.delete('/posts/1')).json();expect(d.isDeleted).toBe(true);}},
{id:'API049',title:'API response content type is JSON',run:async a=>{const r=await a.get('/products/1');expect(r.headers()['content-type']).toContain('application/json');}},
{id:'API050',title:'API request completes within configured timeout',run:async a=>{const start=Date.now();const r=await a.get('/products/1');expect(r.ok()).toBeTruthy();expect(Date.now()-start).toBeLessThan(Number(process.env.API_TIMEOUT_MS||15000));}}
];

for (const c of cases) {
  test(`${c.id} ${c.title} @api`, async ({ request }) => {
    const baseURL = process.env.API_BASE_URL || 'https://dummyjson.com';
    const api = await playwrightRequest.newContext({ baseURL, timeout: Number(process.env.API_TIMEOUT_MS || 15000), extraHTTPHeaders: { Accept: 'application/json' } });
    try { await c.run(api); } finally { await api.dispose(); }
  });
}
