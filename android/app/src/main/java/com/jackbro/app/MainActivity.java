package com.jackbro.app;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Message;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.ProgressBar;
import android.widget.Toast;

/**
 * 서울 투자지도 앱: Streamlit 웹앱을 전체 화면으로 보여주는 껍데기 앱.
 * - 앱 주소는 android/app-url.txt 에서 정합니다 (BuildConfig.APP_URL).
 * - 카카오맵 로드뷰 같은 바깥 링크는 카카오맵 앱이나 브라우저로 엽니다.
 * - 휴대폰은 모바일 화면, 태블릿은 넓은 화면으로 웹앱이 알아서 바꿉니다.
 */
public class MainActivity extends Activity {

    private WebView web;
    private ProgressBar bar;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.WHITE);
        web = new WebView(this);
        bar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        bar.setMax(100);
        root.addView(web, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        root.addView(bar, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 12));
        setContentView(root);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setMediaPlaybackRequiresUserGesture(true);
        // 웹앱의 버튼 링크(네이버 부동산·카카오맵·기사)는 '새 창'으로 열리므로, 새 창 요청을 받아 바깥 앱으로 넘긴다.
        s.setSupportMultipleWindows(true);
        s.setJavaScriptCanOpenWindowsAutomatically(true);
        s.setUserAgentString(s.getUserAgentString() + " JackbroApp/" + BuildConfig.VERSION_NAME);

        CookieManager cm = CookieManager.getInstance();
        cm.setAcceptCookie(true);
        cm.setAcceptThirdPartyCookies(web, true);

        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onCreateWindow(WebView view, boolean isDialog, boolean userGesture, Message resultMsg) {
                // 새 창 주소를 알아내려고 보이지 않는 임시 WebView를 만든 뒤, 주소가 오면 바깥 앱으로 연다.
                WebView tmp = new WebView(MainActivity.this);
                tmp.setWebViewClient(new WebViewClient() {
                    private boolean done = false;
                    private void go(WebView v, Uri u) {
                        if (done || u == null || "about".equals(u.getScheme())) return;
                        done = true;
                        if (!openOutside(u)) web.loadUrl(u.toString());
                        v.stopLoading();
                        v.destroy();
                    }
                    @Override
                    public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest req) {
                        go(v, req.getUrl());
                        return true;
                    }
                    @Override
                    public void onPageStarted(WebView v, String url, Bitmap icon) {
                        if (url != null) go(v, Uri.parse(url));
                    }
                });
                WebView.WebViewTransport t = (WebView.WebViewTransport) resultMsg.obj;
                t.setWebView(tmp);
                resultMsg.sendToTarget();
                return true;
            }

            @Override
            public void onProgressChanged(WebView view, int p) {
                bar.setProgress(p);
                bar.setVisibility(p < 100 ? View.VISIBLE : View.GONE);
            }
        });

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                return openOutside(req.getUrl());
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) {
                    String html = "<html><body style='font-family:sans-serif;text-align:center;padding-top:30vh'>"
                            + "<h3>연결이 안 돼요</h3><p>인터넷 연결을 확인한 뒤 다시 시도해 주세요.</p>"
                            + "<button style='font-size:18px;padding:10px 24px' onclick=\"location.href='"
                            + BuildConfig.APP_URL + "'\">다시 시도</button></body></html>";
                    view.loadDataWithBaseURL(null, html, "text/html", "utf-8", null);
                }
            }
        });

        if (saved != null) {
            web.restoreState(saved);
        } else {
            web.loadUrl(BuildConfig.APP_URL);
        }
    }

    /** Streamlit 주소는 앱 안에서, 나머지(카카오맵 등)는 바깥 앱으로 엽니다. */
    private boolean openOutside(Uri uri) {
        String scheme = uri.getScheme() == null ? "" : uri.getScheme();
        String host = uri.getHost() == null ? "" : uri.getHost();
        boolean inside = (scheme.equals("https") || scheme.equals("http"))
                && (host.endsWith("streamlit.app") || host.endsWith("streamlit.io")
                    || host.endsWith("github.com") || host.endsWith("githubusercontent.com"));
        if (inside) return false;
        try {
            Intent i = scheme.equals("intent")
                    ? Intent.parseUri(uri.toString(), Intent.URI_INTENT_SCHEME)
                    : new Intent(Intent.ACTION_VIEW, uri);
            i.addCategory(Intent.CATEGORY_BROWSABLE);
            startActivity(i);
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, "열 수 있는 앱이 없어요", Toast.LENGTH_SHORT).show();
        } catch (Exception e) {
            Toast.makeText(this, "링크를 열지 못했어요", Toast.LENGTH_SHORT).show();
        }
        return true;
    }

    @Override
    protected void onPause() {
        super.onPause();
        CookieManager.getInstance().flush();  // 비밀번호 기억(쿠키)을 바로 저장
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    /** 웹앱 안의 '◀' (위로 돌아가기) 버튼을 찾아 누르는 스크립트. 찾으면 true. */
    private static final String CLICK_UP_JS =
            "(function(){function f(d){if(!d)return false;var b=d.querySelectorAll('button');"
            + "for(var i=0;i<b.length;i++){var t=(b[i].innerText||'').trim();"
            + "if(t.indexOf('\u25C0')===0){b[i].click();return true;}}"
            + "var fr=d.querySelectorAll('iframe');for(var j=0;j<fr.length;j++){"
            + "try{if(f(fr[j].contentDocument))return true;}catch(e){}}return false;}"
            + "return f(document);})()";

    @Override
    public void onBackPressed() {
        // 1) 구·동 화면이면 웹앱의 '◀' 버튼을 눌러 한 단계 위로
        // 2) 처음 화면이면 앱 안 이전 페이지로, 그것도 없으면 앱 종료
        web.evaluateJavascript(CLICK_UP_JS, result -> {
            if ("true".equals(result)) return;
            if (web.canGoBack()) {
                web.goBack();
            } else {
                finish();
            }
        });
    }
}
