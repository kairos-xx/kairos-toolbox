#define _GNU_SOURCE
#include <ctype.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <direct.h>
#include <windows.h>
#define SEP '\\'
#define MKDIR(p) (_mkdir(p) == 0 || errno == EEXIST)
#else
#include <limits.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#ifdef __APPLE__
#include <mach-o/dyld.h>
#endif
#define SEP '/'
#define MKDIR(p) (mkdir((p), 0700) == 0 || errno == EEXIST)
#endif

#define FOOTER_SIZE 68
#define MAX_INDEX (16u * 1024u * 1024u)
#define MAX_RESOURCES 256
#define TEXT_CAP 1024
static const unsigned char MAGIC[16] = {'J','O','S','T','L','E','v','2',0,0,0,0,0,0,0,0};
static const char *APP_NAME = "__STATIONER_APP_NAME__";
static const char *ARGS_PRE = __STATIONER_ARGS_PRE__;
static const char *ARGS_PYZ = __STATIONER_ARGS_PYZ__;
static const char *ARGS_POST = __STATIONER_ARGS_POST__;
static const int INSTALLER_MODE = __STATIONER_INSTALLER_MODE__;

typedef struct { char name[TEXT_CAP], kind[64], mode[64], sha[65]; uint64_t offset, size; int executable; } Resource;
typedef struct { uint32_t h[8]; uint64_t bits; unsigned char b[64]; size_t n; } Sha;
static const uint32_t K[64]={0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};
#define R(x,n) (((x)>>(n))|((x)<<(32-(n))))
#define C(x,y,z) (((x)&(y))^(~(x)&(z)))
#define M(x,y,z) (((x)&(y))^((x)&(z))^((y)&(z)))
#define A(x) (R(x,2)^R(x,13)^R(x,22))
#define B(x) (R(x,6)^R(x,11)^R(x,25))
#define D(x) (R(x,7)^R(x,18)^((x)>>3))
#define E(x) (R(x,17)^R(x,19)^((x)>>10))
static void st(Sha*c,const unsigned char*d){uint32_t w[64],a,b,x,e,f,g,h,t,u;int i;for(i=0;i<16;i++)w[i]=((uint32_t)d[i*4]<<24)|((uint32_t)d[i*4+1]<<16)|((uint32_t)d[i*4+2]<<8)|d[i*4+3];for(i=16;i<64;i++)w[i]=E(w[i-2])+w[i-7]+D(w[i-15])+w[i-16];a=c->h[0];b=c->h[1];x=c->h[2];u=c->h[3];e=c->h[4];f=c->h[5];g=c->h[6];h=c->h[7];for(i=0;i<64;i++){uint32_t t2=A(a)+M(a,b,x);t=h+B(e)+C(e,f,g)+K[i]+w[i];h=g;g=f;f=e;e=u+t;u=x;x=b;b=a;a=t+t2;}c->h[0]+=a;c->h[1]+=b;c->h[2]+=x;c->h[3]+=u;c->h[4]+=e;c->h[5]+=f;c->h[6]+=g;c->h[7]+=h;}
static void si(Sha*c){uint32_t v[8]={0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19};memcpy(c->h,v,sizeof(v));c->bits=0;c->n=0;}
static void su(Sha*c,const unsigned char*d,size_t n){size_t i;for(i=0;i<n;i++){c->b[c->n++]=d[i];if(c->n==64){st(c,c->b);c->bits+=512;c->n=0;}}}
static void sf(Sha*c,unsigned char o[32]){size_t i=c->n,j;c->b[i++]=128;if(i>56){while(i<64)c->b[i++]=0;st(c,c->b);i=0;}while(i<56)c->b[i++]=0;c->bits+=(uint64_t)c->n*8;for(j=0;j<8;j++)c->b[63-j]=(unsigned char)(c->bits>>(j*8));st(c,c->b);for(j=0;j<8;j++){o[j*4]=(unsigned char)(c->h[j]>>24);o[j*4+1]=(unsigned char)(c->h[j]>>16);o[j*4+2]=(unsigned char)(c->h[j]>>8);o[j*4+3]=(unsigned char)c->h[j];}}
static void hx(const unsigned char*d,char*o){static const char*h="0123456789abcdef";int i;for(i=0;i<32;i++){o[i*2]=h[d[i]>>4];o[i*2+1]=h[d[i]&15];}o[64]=0;}
static uint32_t u32(const unsigned char*p){return p[0]|((uint32_t)p[1]<<8)|((uint32_t)p[2]<<16)|((uint32_t)p[3]<<24);}
static uint64_t u64(const unsigned char*p){uint64_t v=0;int i;for(i=7;i>=0;i--)v=(v<<8)|p[i];return v;}
static int js(const char*p,const char*k,char*o,size_t z){char q[96];const char*a,*b;size_t n;snprintf(q,sizeof(q),"\"%s\":\"",k);a=strstr(p,q);if(!a)return 0;a+=strlen(q);b=strchr(a,'\"');if(!b||(n=(size_t)(b-a))>=z)return 0;memcpy(o,a,n);o[n]=0;return 1;}
static int ju(const char*p,const char*k,uint64_t*o){char q[96];const char*a;unsigned long long v;snprintf(q,sizeof(q),"\"%s\":",k);a=strstr(p,q);return a&&sscanf(a+strlen(q),"%llu",&v)==1?(*o=(uint64_t)v,1):0;}
static int jb(const char*p,const char*k,int*o){char q[96];const char*a;snprintf(q,sizeof(q),"\"%s\":",k);a=strstr(p,q);if(!a)return 0;a+=strlen(q);*o=strncmp(a,"true",4)==0;return 1;}
static int parse(char*i,Resource*r,int*n){char*p=i;*n=0;while((p=strstr(p,"{\"executable\":"))){if(*n>=MAX_RESOURCES)return 0;if(!jb(p,"executable",&r[*n].executable)||!js(p,"kind",r[*n].kind,64)||!js(p,"mode",r[*n].mode,64)||!js(p,"name",r[*n].name,TEXT_CAP)||!ju(p,"offset",&r[*n].offset)||!js(p,"sha256",r[*n].sha,65)||!ju(p,"size",&r[*n].size))return 0;(*n)++;p++;}return *n>0;}
static int self(char*out,size_t z){
#ifdef _WIN32
DWORD n=GetModuleFileNameA(NULL,out,(DWORD)z);return n>0&&n<z;
#elif defined(__APPLE__)
uint32_t n=(uint32_t)z;return _NSGetExecutablePath(out,&n)==0;
#else
ssize_t n=readlink("/proc/self/exe",out,z-1);if(n<0||(size_t)n>=z-1)return 0;out[n]=0;return 1;
#endif
}
static int tree(const char*p){char q[4096];size_t i,n=strlen(p);if(n>=sizeof(q))return 0;memcpy(q,p,n+1);for(i=1;i<n;i++)if(q[i]=='/'||q[i]=='\\'){char c=q[i];
#ifdef _WIN32
if(i==2&&q[1]==':')continue;
#endif
q[i]=0;if(*q&&!MKDIR(q))return 0;q[i]=c;}return MKDIR(q);}
static int root(const char*m,char*out,size_t z){const char*h,*x;
#ifdef _WIN32
x=getenv(strcmp(m,"cache")==0?"LOCALAPPDATA":"APPDATA");if(!x)x=getenv("TEMP");return x&&snprintf(out,z,"%s\\%s",x,APP_NAME)<(int)z;
#elif defined(__APPLE__)
h=getenv("HOME");return h&&snprintf(out,z,"%s/Library/%s/%s",h,strcmp(m,"cache")==0?"Caches":"Application Support",APP_NAME)<(int)z;
#else
h=getenv("HOME");x=getenv(strcmp(m,"cache")==0?"XDG_CACHE_HOME":"XDG_DATA_HOME");if(x)return snprintf(out,z,"%s/%s",x,APP_NAME)<(int)z;return h&&snprintf(out,z,"%s/%s/%s",h,strcmp(m,"cache")==0?".cache":".local/share",APP_NAME)<(int)z;
#endif
}
static int temp(char*out,size_t z){
#ifdef _WIN32
char b[MAX_PATH];DWORD n=GetTempPathA(MAX_PATH,b);return n&&snprintf(out,z,"%sstationer-portable-%lu",b,(unsigned long)GetCurrentProcessId())<(int)z&&tree(out);
#else
if (z < 24) return 0;
strcpy(out,"/tmp/stationer-portable-XXXXXX");
return mkdtemp(out)!=NULL;
#endif
}
static int vf(FILE*f,const Resource*r){unsigned char b[65536],d[32];char h[65];uint64_t n=r->size;Sha c;
#ifdef _WIN32
if(_fseeki64(f,(long long)r->offset,SEEK_SET))return 0;
#else
if(fseeko(f,(off_t)r->offset,SEEK_SET))return 0;
#endif
si(&c);while(n){size_t w=n<sizeof(b)?(size_t)n:sizeof(b);if(fread(b,1,w,f)!=w)return 0;su(&c,b,w);n-=w;}sf(&c,d);hx(d,h);return strcmp(h,r->sha)==0;}
static int cp(FILE*f,const Resource*r,const char*p,int overwrite){FILE*o;unsigned char b[65536];uint64_t n=r->size;if(!overwrite&&(o=fopen(p,"rb"))){fclose(o);return 1;}
#ifdef _WIN32
if(_fseeki64(f,(long long)r->offset,SEEK_SET))return 0;
#else
if(fseeko(f,(off_t)r->offset,SEEK_SET))return 0;
#endif
o=fopen(p,"wb");if(!o)return 0;while(n){size_t w=n<sizeof(b)?(size_t)n:sizeof(b);if(fread(b,1,w,f)!=w||fwrite(b,1,w,o)!=w){fclose(o);return 0;}n-=w;}fclose(o);
#ifndef _WIN32
if(r->executable)chmod(p,0700);
#endif
return 1;}
static void token(const char*i,char*o,size_t z){size_t n;for(n=0;i[n]&&n+1<z;n++){unsigned char c=(unsigned char)i[n];o[n]=(char)(isalnum(c)?toupper(c):'_');}o[n]=0;}
static void env(const char*k,const char*v){
#ifdef _WIN32
SetEnvironmentVariableA(k,v);
#else
setenv(k,v,1);
#endif
}
static int run(char**a){
#ifdef _WIN32
size_t z=32768,n=0;char*c=calloc(z,1);STARTUPINFOA s;PROCESS_INFORMATION p;DWORD e=1;int i;if(!c)return 1;for(i=0;a[i];i++){int w=snprintf(c+n,z-n,"%s\"%s\"",i?" ":"",a[i]);if(w<0||(size_t)w>=z-n){free(c);return 1;}n+=(size_t)w;}ZeroMemory(&s,sizeof(s));s.cb=sizeof(s);ZeroMemory(&p,sizeof(p));if(!CreateProcessA(NULL,c,NULL,NULL,TRUE,0,NULL,NULL,&s,&p)){free(c);return GetLastError()==ERROR_FILE_NOT_FOUND?127:126;}free(c);WaitForSingleObject(p.hProcess,INFINITE);GetExitCodeProcess(p.hProcess,&e);CloseHandle(p.hThread);CloseHandle(p.hProcess);return (int)e;
#else
pid_t p=fork();int s;if(p==0){execvp(a[0],a);_exit(errno==ENOENT?127:126);}if(p<0||waitpid(p,&s,0)<0)return 1;if(WIFEXITED(s))return WEXITSTATUS(s);return WIFSIGNALED(s)?128+WTERMSIG(s):1;
#endif
}

static int selector_has(const char*spec,const char*needle){
 size_t n=strlen(needle);const char*p=spec;
 while(*p){const char*e=strchr(p,31);size_t z=e?(size_t)(e-p):strlen(p);
  if(z==n&&!memcmp(p,needle,n))return 1;
  if(!e)break;
  p=e+1;
 }
 return 0;
}
static int option_selected(const char*spec,const char*arg){
 const char*eq=strchr(arg,'=');char name[TEXT_CAP],wild[TEXT_CAP];size_t n;
 if(strncmp(arg,"--",2))return 0;
 n=eq?(size_t)(eq-arg):strlen(arg);
 if(n+1>sizeof(name))return 0;
 memcpy(name,arg,n);name[n]=0;
 if(selector_has(spec,name))return 1;
 if(n+3>sizeof(wild))return 0;
 memcpy(wild,name,n);wild[n]='=';wild[n+1]='*';wild[n+2]=0;
 return selector_has(spec,wild);
}
static int all_selected(const char*spec){return selector_has(spec,"*");}
static char** routed(const char*spec,int argc,char**argv,int prefix,char**head){
 char**out=calloc((size_t)argc+(size_t)prefix+2,sizeof(char*));int i,k=0,pos=0;
 if(!out)return NULL;
 for(i=0;i<prefix;i++)out[k++]=head[i];
 if(all_selected(spec)){for(i=1;i<argc;i++)out[k++]=argv[i];return out;}
 for(i=1;i<argc;i++){
  char idx[32];int selected=0;
  if(!strncmp(argv[i],"--",2)){
   selected=option_selected(spec,argv[i]);
   if(selected){out[k++]=argv[i];
    if(!strchr(argv[i],'=')&&i+1<argc&&strncmp(argv[i+1],"--",2))out[k++]=argv[++i];
   }
  }else{
   snprintf(idx,sizeof(idx),"%d",pos++);selected=selector_has(spec,idx);
   if(selected)out[k++]=argv[i];
  }
 }
 return out;
}
static int join_path(char *out,size_t z,const char *a,const char *b){size_t na=strlen(a),nb=strlen(b);if(na+1+nb+1>z)return 0;memcpy(out,a,na);out[na]=SEP;memcpy(out+na+1,b,nb+1);return 1;}
static int copy_text(char*out,size_t z,const char*in){size_t n=strlen(in);if(n+1>z)return 0;memcpy(out,in,n+1);return 1;}
int main(int argc,char**argv){
 char me[4096],td[4096],base[4096],path[4096],key[1200],tok[1024],pyz[4096]="",hook[4096]="",post[4096]="",handoff[4096]="";
 unsigned char foot[FOOTER_SIZE],dig[32];char hex[65],expect[65];uint64_t io,is;uint32_t ver;long long fs;
 FILE*f;char*idx;Resource rr[MAX_RESOURCES];int nr=0,i,res=1;
 if(!self(me,sizeof(me))||!temp(td,sizeof(td)))return 111;
 env("STATIONER_TEMP_DIR",td);
 if(root("persistent",base,sizeof(base)))env("STATIONER_APP_DATA_DIR",base);
 if(INSTALLER_MODE){char bootstrap_id[96];
  env("STATIONER_INSTALLER_MODE","1");
#ifdef _WIN32
  snprintf(bootstrap_id,sizeof(bootstrap_id),"%s-%lu",APP_NAME,(unsigned long)GetCurrentProcessId());
#else
  snprintf(bootstrap_id,sizeof(bootstrap_id),"%s-%lu",APP_NAME,(unsigned long)getpid());
#endif
  env("STATIONER_BOOTSTRAP_ID",bootstrap_id);
 }
 f=fopen(me,"rb");if(!f)return 112;
#ifdef _WIN32
 _fseeki64(f,0,SEEK_END);fs=_ftelli64(f);if(fs<FOOTER_SIZE||_fseeki64(f,fs-FOOTER_SIZE,SEEK_SET))return 113;
#else
 fseeko(f,0,SEEK_END);fs=(long long)ftello(f);if(fs<FOOTER_SIZE||fseeko(f,(off_t)(fs-FOOTER_SIZE),SEEK_SET))return 113;
#endif
 if(fread(foot,1,FOOTER_SIZE,f)!=FOOTER_SIZE||memcmp(foot,MAGIC,16))return 114;
 ver=u32(foot+16);io=u64(foot+20);is=u64(foot+28);
 if(ver!=2||is>MAX_INDEX||io>(uint64_t)(fs-FOOTER_SIZE)||is>(uint64_t)(fs-FOOTER_SIZE)-io)return 115;
 idx=malloc((size_t)is+1);if(!idx)return 116;
#ifdef _WIN32
 if(_fseeki64(f,(long long)io,SEEK_SET)){free(idx);return 117;}
#else
 if(fseeko(f,(off_t)io,SEEK_SET)){free(idx);return 117;}
#endif
 if(fread(idx,1,(size_t)is,f)!=(size_t)is){free(idx);return 117;}idx[is]=0;
 {Sha c;si(&c);su(&c,(unsigned char*)idx,(size_t)is);sf(&c,dig);hx(dig,hex);hx(foot+36,expect);}
 if(strcmp(hex,expect)||!parse(idx,rr,&nr)){free(idx);return 118;}free(idx);
 for(i=0;i<nr;i++){
  Resource*r=&rr[i];if(!vf(f,r)){fclose(f);return 120;}
  if(!strcmp(r->mode,"temp")){if(!join_path(path,sizeof(path),td,r->name)){fclose(f);return 121;}}
  else{
   if(!root(r->mode,base,sizeof(base))){fclose(f);return 121;}
   if(!strcmp(r->mode,"cache")){char hashed[4096];char suffix[17];memcpy(suffix,r->sha,16);suffix[16]=0;if(!join_path(hashed,sizeof(hashed),base,suffix)||!copy_text(base,sizeof(base),hashed)){fclose(f);return 121;}}
   if(!tree(base)||!join_path(path,sizeof(path),base,r->name)){fclose(f);return 122;}
  }
  if(!cp(f,r,path,strcmp(r->mode,"persistent")!=0)){fclose(f);return 123;}
  token(r->name,tok,sizeof(tok));
  {const char*prefix=!strcmp(r->kind,"sqlite")?"STATIONER_SQLITE_":"STATIONER_RESOURCE_";size_t a=strlen(prefix),b=strlen(tok);if(a+b+1>sizeof(key)){fclose(f);return 123;}memcpy(key,prefix,a);memcpy(key+a,tok,b+1);}
  env(key,path);
  if(!strcmp(r->kind,"pyz")&&!copy_text(pyz,sizeof(pyz),path)){fclose(f);return 123;}
  if(!strcmp(r->kind,"pre_run")&&!copy_text(hook,sizeof(hook),path)){fclose(f);return 123;}
  if(!strcmp(r->kind,"post_run")&&!copy_text(post,sizeof(post),path)){fclose(f);return 123;}
 }
 fclose(f);
 if(*hook){
#ifdef _WIN32
  char*head[]={"cmd.exe","/D","/S","/C",hook};char**hargs=routed(ARGS_PRE,argc,argv,5,head);
#else
  char*head[]={"/bin/sh",hook};char**hargs=routed(ARGS_PRE,argc,argv,2,head);
#endif
  if(!hargs)return 125;
  res=run(hargs);free(hargs);if(res)return res;
 }
 if(!*pyz)return 124;
 {
  const char*chosen=getenv("STATIONER_PYTHON");char*head[2];char**a;
  if(INSTALLER_MODE&&join_path(handoff,sizeof(handoff),td,"python.path")){
   FILE*pf=fopen(handoff,"rb");
   if(pf){if(fgets(path,sizeof(path),pf)){path[strcspn(path,"\r\n")]=0;if(*path)chosen=path;}fclose(pf);}
  }
#ifdef _WIN32
  head[0]=(char*)(chosen&&*chosen?chosen:"python.exe");
#else
  head[0]=(char*)(chosen&&*chosen?chosen:"python3");
#endif
  head[1]=pyz;a=routed(ARGS_PYZ,argc,argv,2,head);if(!a)return 125;
#ifndef _WIN32
  if(!*post){execvp(a[0],a);res=errno==ENOENT?127:126;}else res=run(a);
#else
  res=run(a);if(res==127&&(!chosen||!*chosen)){a[0]="py.exe";res=run(a);}
#endif
  free(a);
 }
 if(*post){
#ifdef _WIN32
  char*head[]={"cmd.exe","/D","/S","/C",post};char**pargs=routed(ARGS_POST,argc,argv,5,head);
#else
  char*head[]={"/bin/sh",post};char**pargs=routed(ARGS_POST,argc,argv,2,head);
#endif
  int post_res;if(!pargs)return 125;post_res=run(pargs);free(pargs);if(post_res)return post_res;
 }
 return res;
}
