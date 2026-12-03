<?php

namespace App\Http\Controllers;

use Illuminate\Http\Request;
use Illuminate\Support\Facades\Http;

/**
 * Thin proxy so the FaceSwap API key never reaches the browser.
 * Routes (routes/web.php):
 *   Route::view('/tools/faceswap', 'tools.faceswap', ['apiBase' => '/tools/faceswap-api']);
 *   Route::any('/tools/faceswap-api/api/v1/{path}', [FaceSwapProxyController::class, 'forward'])->where('path', '.*');
 * config/services.php:  'faceswap' => ['url' => env('FACESWAP_URL'), 'key' => env('FACESWAP_API_KEY')],
 */
class FaceSwapProxyController extends Controller
{
    public function forward(Request $request, string $path)
    {
        $url = rtrim(config('services.faceswap.url'), '/') . '/api/v1/' . $path;
        $http = Http::withHeaders(['X-API-Key' => (string) config('services.faceswap.key')])->timeout(600);

        if ($request->allFiles()) {
            foreach ($request->allFiles() as $name => $file) {
                $http = $http->attach($name, fopen($file->getRealPath(), 'r'), $file->getClientOriginalName());
            }
            $res = $http->post($url, $request->except(array_keys($request->allFiles())));
        } else {
            $res = $http->send($request->method(), $url);
        }

        return response($res->body(), $res->status())
            ->header('Content-Type', $res->header('Content-Type') ?: 'application/json');
    }
}
