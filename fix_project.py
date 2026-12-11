import os

def main():
    app_dir = 'app'
    if not os.path.exists(app_dir):
        print("Project directory not found!")
        return

    # 1. إضافة الحزمة إلى pubspec.yaml (ميزة التحديث التلقائي)
    pubspec_path = os.path.join(app_dir, 'pubspec.yaml')
    if os.path.exists(pubspec_path):
        with open(pubspec_path, 'r', encoding='utf-8') as f: c = f.read()
        if 'github_release_apk_updater' not in c:
            c = c.replace('dependencies:\n  flutter:\n    sdk: flutter', 'dependencies:\n  flutter:\n    sdk: flutter\n  github_release_apk_updater: ^1.0.6')
            with open(pubspec_path, 'w', encoding='utf-8') as f: f.write(c)

    # 2. تعديل مسار الحفظ وإضافة import (في channels_screen)
    path = os.path.join(app_dir, 'lib/features/channels/channels_screen.dart')
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f: c = f.read()
        if "import 'dart:io';" not in c:
            c = "import 'dart:io';\n" + c
        c = c.replace("final dir = await getApplicationDocumentsDirectory();", "final dir = await getExternalStorageDirectory() ?? await getApplicationDocumentsDirectory();\n      final outDir = Directory('${dir.path}/ShahidPlus');\n      if (!await outDir.exists()) await outDir.create(recursive: true);")
        c = c.replace("final outputPath = '${dir.path}/recordings/${safeName}_$ts.mkv';", "final outputPath = '${outDir.path}/${safeName}_$ts.mkv';")
        with open(path, 'w', encoding='utf-8') as f: f.write(c)

    # 3. إنشاء ملف mpv_stream_recorder.dart
    mpv_code = """import 'dart:async';
import 'dart:io';
import 'package:media_kit/media_kit.dart';

class MpvStreamRecorder {
  final String playlistUrl;
  final String outputPath;

  Player? _player;
  DateTime? _startedAt;
  bool _stopped = false;
  bool _fullyStopped = false;

  MpvStreamRecorder({required this.playlistUrl, required this.outputPath});

  Duration get elapsed => _startedAt == null ? Duration.zero : DateTime.now().difference(_startedAt!);
  bool get isFullyStopped => _fullyStopped;
  void stop() => _stopped = true;

  Future<void> _trySetProperty(Player player, String name, String value) async {
    try {
      final dynamic p = player;
      final dynamic platform = p.platform;
      if (platform != null) await platform.setProperty(name, value);
    } catch (_) {}
  }

  Future<void> run() async {
    _startedAt = DateTime.now();
    await File(outputPath).parent.create(recursive: true);
    final player = Player();
    _player = player;

    try {
      try { await player.setVolume(0); } catch (_) {}
      await _trySetProperty(player, 'stream-record', outputPath);
      await player.open(Media(playlistUrl), play: true);

      int lastSize = 0, stalledTicks = 0;
      const stallLimitTicks = 25;

      while (!_stopped) {
        await Future.delayed(const Duration(seconds: 1));
        if (_stopped) break;
        try {
          final f = File(outputPath);
          final size = await f.exists() ? await f.length() : 0;
          if (size <= lastSize) stalledTicks++; else stalledTicks = 0;
          lastSize = size;
          if (stalledTicks >= stallLimitTicks) {
            stalledTicks = 0;
            try { await player.open(Media(playlistUrl), play: true); } catch (_) {}
          }
        } catch (_) {}
      }
    } finally {
      await _trySetProperty(player, 'stream-record', '');
      await Future.delayed(const Duration(milliseconds: 800));
      try { await player.stop(); } catch (_) {}
      try { player.dispose(); } catch (_) {}
      await Future.delayed(const Duration(milliseconds: 800));
      _fullyStopped = true;
    }
  }
}
"""
    with open(os.path.join(app_dir, 'lib/core/mpv_stream_recorder.dart'), 'w', encoding='utf-8') as f: f.write(mpv_code)

    # 4. كتابة background_recording_service بالكامل
    bg_service_code = """import 'dart:async';
import 'dart:io';
import 'package:shared_preferences/shared_preferences.dart';
import 'mpv_stream_recorder.dart';
import 'recordings_service.dart';
import 'auto_alerts_checker.dart';

const kLastRecordingFailureKey = 'last_recording_failure_v1';

class BackgroundRecordingService {
  BackgroundRecordingService._();
  static final BackgroundRecordingService instance = BackgroundRecordingService._();

  MpvStreamRecorder? _current;
  Timer? _ticker;
  Timer? _alertsTimer;
  bool _finishing = false;

  String? _channelId;
  String? _channelName;
  String? _outputPath;
  int? _startedAtMs;
  int? _maxDurationSeconds;

  final _progressController = StreamController<Map<String, dynamic>?>.broadcast();
  final _stoppedController = StreamController<Map<String, dynamic>?>.broadcast();

  Stream<Map<String, dynamic>?> get progressStream => _progressController.stream;
  Stream<Map<String, dynamic>?> get stoppedStream => _stoppedController.stream;

  bool get isRecording => _current != null;
  String? get recordingChannelId => _current == null ? null : _channelId;
  Duration get recordingElapsed => _current?.elapsed ?? Duration.zero;
  int? get recordingMaxDurationSeconds => _current == null ? null : _maxDurationSeconds;

  Future<void> ensureConfigured() async {}

  Future<void> ensureServiceRunning() async {
    _alertsTimer ??= Timer.periodic(const Duration(minutes: 5), (_) {
      runAutoAlertsCheck().catchError((_) {});
    });
    runAutoAlertsCheck().catchError((_) {});
  }

  Future<void> startRecording({
    required String channelId,
    required String channelName,
    required String playlistUrl,
    required String outputPath,
    int? maxDurationSeconds,
  }) async {
    if (_current != null) await _finishRecording();
    _channelId = channelId;
    _channelName = channelName;
    _outputPath = outputPath;
    _startedAtMs = DateTime.now().millisecondsSinceEpoch;
    _maxDurationSeconds = maxDurationSeconds;

    final recorder = MpvStreamRecorder(playlistUrl: playlistUrl, outputPath: outputPath);
    _current = recorder;
    recorder.run().catchError((_) => _finishRecording());

    _ticker?.cancel();
    _ticker = Timer.periodic(const Duration(seconds: 1), (_) {
      try {
        final elapsed = _current?.elapsed ?? Duration.zero;
        _progressController.add({'elapsedSeconds': elapsed.inSeconds, 'channelId': _channelId});
        if (_maxDurationSeconds != null && elapsed.inSeconds >= _maxDurationSeconds!) _finishRecording();
      } catch (_) {}
    });
  }

  Future<bool> stopRecording() => _finishRecording();

  Future<bool> _finishRecording() async {
    if (_finishing) return false;
    _finishing = true;
    bool success = false;
    try {
      _ticker?.cancel();
      _ticker = null;
      final rec = _current;
      if (rec == null) return false;
      
      rec.stop();
      for (int i = 0; i < 50 && !rec.isFullyStopped; i++) {
        await Future.delayed(const Duration(milliseconds: 200));
      }
      await Future.delayed(const Duration(milliseconds: 1000));

      final durationSeconds = _startedAtMs == null ? 0 : ((DateTime.now().millisecondsSinceEpoch - _startedAtMs!) / 1000).round();

      if (_channelName != null && _outputPath != null) {
        try {
          final file = File(_outputPath!);
          final sizeBytes = await file.exists() ? await file.length() : 0;

          if (sizeBytes < 32 * 1024) {
            if (await file.exists()) { try { await file.delete(); } catch (_) {} }
            try {
              final prefs = await SharedPreferences.getInstance();
              await prefs.setString(kLastRecordingFailureKey, 'لم نتمكن من تسجيل محتوى حقيقي من "$_channelName" — قد يكون الخادم يمنع التسجيل.');
            } catch (_) {}
            success = false;
          } else {
            await RecordingsService.instance.add(RecordingItem(
              id: DateTime.now().millisecondsSinceEpoch.toString(),
              channelName: _channelName!,
              filePath: _outputPath!,
              createdAtMs: _startedAtMs ?? DateTime.now().millisecondsSinceEpoch,
              durationSeconds: durationSeconds,
            ));
            success = true;
          }
        } catch (_) { success = false; }
      }
      _stoppedController.add({'channelId': _channelId, 'channelName': _channelName, 'outputPath': _outputPath, 'durationSeconds': durationSeconds, 'success': success});
    } catch (_) {} finally {
      _current = null;
      _finishing = false;
    }
    return success;
  }
}
"""
    with open(os.path.join(app_dir, 'lib/core/background_recording_service.dart'), 'w', encoding='utf-8') as f: f.write(bg_service_code)

    # 5. مشغل الفيديو الاحترافي الجديد
    player_code = """import 'dart:async';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:media_kit/media_kit.dart';
import 'package:media_kit_video/media_kit_video.dart';
import 'package:path_provider/path_provider.dart';
import '../../core/models.dart';
import '../../core/favorites_service.dart';
import '../../core/watch_stats_service.dart';
import '../../core/background_recording_service.dart';
import '../../core/recording_duration_picker.dart';

class PlayerScreen extends StatefulWidget {
  final Channel channel;
  const PlayerScreen({super.key, required this.channel});

  @override
  State<PlayerScreen> createState() => _PlayerScreenState();
}

class _PlayerScreenState extends State<PlayerScreen> {
  late final Player _player;
  late final VideoController _controller;

  bool _isRecording = false;
  Duration _recordingElapsed = Duration.zero;
  StreamSubscription? _progressSub;
  StreamSubscription? _stoppedSub;

  bool _showControls = true;
  Timer? _hideControlsTimer;
  Duration _position = Duration.zero;
  Duration _duration = Duration.zero;
  bool _isPlaying = true;

  @override
  void initState() {
    super.initState();
    SystemChrome.setPreferredOrientations([DeviceOrientation.landscapeLeft, DeviceOrientation.landscapeRight]);

    _player = Player();
    _controller = VideoController(_player);
    _player.open(Media(widget.channel.streamUrl));

    _player.stream.position.listen((pos) { if (mounted) setState(() => _position = pos); });
    _player.stream.duration.listen((dur) { if (mounted) setState(() => _duration = dur); });
    _player.stream.playing.listen((playing) { if (mounted) setState(() => _isPlaying = playing); });

    FavoritesService.instance.setLastWatched(widget.channel.id, widget.channel.name);
    WatchStatsService.instance.recordView(widget.channel.id);

    if (BackgroundRecordingService.instance.recordingChannelId == widget.channel.id) {
      _isRecording = true;
      _recordingElapsed = BackgroundRecordingService.instance.recordingElapsed;
    }

    _progressSub = BackgroundRecordingService.instance.progressStream.listen((data) {
      if (data != null && data['channelId'] == widget.channel.id && mounted) {
        setState(() { _isRecording = true; _recordingElapsed = Duration(seconds: data['elapsedSeconds']); });
      }
    });

    _stoppedSub = BackgroundRecordingService.instance.stoppedStream.listen((data) {
      if (data != null && data['channelId'] == widget.channel.id && mounted) {
        setState(() { _isRecording = false; _recordingElapsed = Duration.zero; });
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(
          content: Text(data['success'] == true ? 'تم حفظ التسجيل بنجاح' : 'فشل حفظ التسجيل'),
          backgroundColor: data['success'] == true ? Colors.green : Colors.red,
        ));
      }
    });

    _startHideTimer();
  }

  void _startHideTimer() {
    _hideControlsTimer?.cancel();
    _hideControlsTimer = Timer(const Duration(seconds: 4), () {
      if (mounted && _isPlaying) setState(() => _showControls = false);
    });
  }

  void _toggleControls() {
    setState(() => _showControls = !_showControls);
    if (_showControls) _startHideTimer();
  }

  Future<void> _showCinematicAd() async {
    await showDialog(
      context: context,
      builder: (context) => Dialog(
        backgroundColor: Colors.transparent,
        child: Container(
          padding: const EdgeInsets.all(20),
          decoration: BoxDecoration(
            gradient: const LinearGradient(colors: [Color(0xFF1E1E2C), Color(0xFF2C1E3F)], begin: Alignment.topLeft, end: Alignment.bottomRight),
            borderRadius: BorderRadius.circular(20),
            border: Border.all(color: Colors.amber.withOpacity(0.5), width: 1.5),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Align(
                alignment: Alignment.topRight,
                child: GestureDetector(
                  onTap: () => Navigator.pop(context),
                  child: const Icon(Icons.close, color: Colors.white54, size: 28),
                ),
              ),
              const Icon(Icons.movie_creation_rounded, color: Colors.amber, size: 60),
              const SizedBox(height: 15),
              const Text('اصنع محتواك السينمائي!', style: TextStyle(color: Colors.white, fontSize: 22, fontWeight: FontWeight.bold)),
              const SizedBox(height: 10),
              const Text('يمكنك الآن تسجيل قنواتك المفضلة بجودة عالية، وإضافة التعديلات، ونشرها على وسائل التواصل الاجتماعي.', textAlign: TextAlign.center, style: TextStyle(color: Colors.white70, fontSize: 14, height: 1.5)),
              const SizedBox(height: 20),
              ElevatedButton(
                style: ElevatedButton.styleFrom(backgroundColor: Colors.amber, foregroundColor: Colors.black, shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)), padding: const EdgeInsets.symmetric(horizontal: 30, vertical: 12)),
                onPressed: () => Navigator.pop(context),
                child: const Text('ابدأ الإبداع الآن', style: TextStyle(fontWeight: FontWeight.bold)),
              )
            ],
          ),
        ),
      ),
    );
  }

  Future<void> _toggleRecording() async {
    if (!_isRecording) await _showCinematicAd();

    if (_isRecording) {
      await BackgroundRecordingService.instance.stopRecording();
    } else {
      final chosen = await showRecordingDurationPicker(context);
      if (chosen == -1) return;

      try {
        final dir = await getExternalStorageDirectory() ?? await getApplicationDocumentsDirectory();
        final outDir = Directory('${dir.path}/ShahidPlus');
        if (!await outDir.exists()) await outDir.create(recursive: true);

        final safeName = widget.channel.id.replaceAll(RegExp(r'[^A-Za-z0-9_\\-]'), '_');
        final ts = DateTime.now().millisecondsSinceEpoch;
        final outputPath = '${outDir.path}/${safeName}_$ts.mkv';

        await BackgroundRecordingService.instance.startRecording(
          channelId: widget.channel.id,
          channelName: widget.channel.name,
          playlistUrl: widget.channel.streamUrl,
          outputPath: outputPath,
          maxDurationSeconds: chosen,
        );
      } catch (e) {
        if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('تعذر بدء التسجيل: $e')));
      }
    }
  }

  String _fmt(Duration d) {
    final m = d.inMinutes.remainder(60).toString().padLeft(2, '0');
    final s = d.inSeconds.remainder(60).toString().padLeft(2, '0');
    return d.inHours > 0 ? '${d.inHours}:$m:$s' : '$m:$s';
  }

  @override
  void dispose() {
    _hideControlsTimer?.cancel();
    _progressSub?.cancel();
    _stoppedSub?.cancel();
    _player.dispose();
    SystemChrome.setPreferredOrientations([DeviceOrientation.portraitUp]);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.black,
      body: GestureDetector(
        onTap: _toggleControls,
        child: Stack(
          children: [
            Center(child: Video(controller: _controller)),
            
            if (_showControls)
              Positioned(
                top: 0, left: 0, right: 0,
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 20),
                  decoration: const BoxDecoration(gradient: LinearGradient(colors: [Colors.black87, Colors.transparent], begin: Alignment.topCenter, end: Alignment.bottomCenter)),
                  child: SafeArea(
                    bottom: false,
                    child: Row(
                      children: [
                        IconButton(icon: const Icon(Icons.arrow_back, color: Colors.white), onPressed: () => Navigator.pop(context)),
                        const SizedBox(width: 10),
                        Expanded(child: Text(widget.channel.name, style: const TextStyle(color: Colors.white, fontSize: 18, fontWeight: FontWeight.bold), overflow: TextOverflow.ellipsis)),
                        if (_isRecording)
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                            decoration: BoxDecoration(color: Colors.red.withOpacity(0.8), borderRadius: BorderRadius.circular(15)),
                            child: Row(
                              children: [
                                const Icon(Icons.fiber_manual_record, color: Colors.white, size: 14),
                                const SizedBox(width: 5),
                                Text(_fmt(_recordingElapsed), style: const TextStyle(color: Colors.white, fontWeight: FontWeight.bold)),
                              ],
                            ),
                          ),
                      ],
                    ),
                  ),
                ),
              ),

            if (_showControls)
              Positioned(
                bottom: 0, left: 0, right: 0,
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 20),
                  decoration: const BoxDecoration(gradient: LinearGradient(colors: [Colors.transparent, Colors.black87], begin: Alignment.topCenter, end: Alignment.bottomCenter)),
                  child: SafeArea(
                    top: false,
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Row(
                          mainAxisAlignment: MainAxisAlignment.spaceBetween,
                          children: [
                            Text(_fmt(_position), style: const TextStyle(color: Colors.white, fontSize: 12)),
                            Text(_fmt(_duration), style: const TextStyle(color: Colors.white70, fontSize: 12)),
                          ],
                        ),
                        SliderTheme(
                          data: SliderTheme.of(context).copyWith(
                            trackHeight: 3, thumbShape: const RoundSliderThumbShape(enabledThumbRadius: 6), overlayShape: const RoundSliderOverlayShape(overlayRadius: 14),
                          ),
                          child: Slider(
                            value: _position.inSeconds.toDouble(),
                            min: 0,
                            max: _duration.inSeconds.toDouble() > 0 ? _duration.inSeconds.toDouble() : 1,
                            onChanged: (val) => _player.seek(Duration(seconds: val.toInt())),
                            activeColor: Colors.amber,
                            inactiveColor: Colors.white30,
                          ),
                        ),
                        Row(
                          mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                          children: [
                            IconButton(icon: const Icon(Icons.volume_up, color: Colors.white), onPressed: () {}),
                            IconButton(
                              iconSize: 50,
                              icon: Icon(_isPlaying ? Icons.pause_circle_filled : Icons.play_circle_filled, color: Colors.white),
                              onPressed: () => _player.playOrPause(),
                            ),
                            IconButton(
                              icon: Icon(_isRecording ? Icons.stop_circle : Icons.fiber_manual_record, color: _isRecording ? Colors.red : Colors.white, size: 30),
                              onPressed: _toggleRecording,
                            ),
                            IconButton(icon: const Icon(Icons.fullscreen, color: Colors.white), onPressed: () {}),
                          ],
                        ),
                      ],
                    ),
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}
"""
    with open(os.path.join(app_dir, 'lib/features/player/player_screen.dart'), 'w', encoding='utf-8') as f: f.write(player_code)

    # 6. تعديل شاشة التسجيلات لإضافة الإعلان (تم إصلاح خطأ initState)
    rec_path = os.path.join(app_dir, 'lib/features/recordings/recordings_screen.dart')
    if os.path.exists(rec_path):
        with open(rec_path, 'r', encoding='utf-8') as f: c = f.read()
        if 'showCinematicAd' not in c:
            ad_func = """
  void _showCinematicAd() {
    showDialog(
      context: context,
      builder: (context) => Dialog(
        backgroundColor: Colors.transparent,
        child: Container(
          padding: const EdgeInsets.all(20),
          decoration: BoxDecoration(
            gradient: const LinearGradient(colors: [Color(0xFF1E1E2C), Color(0xFF2C1E3F)], begin: Alignment.topLeft, end: Alignment.bottomRight),
            borderRadius: BorderRadius.circular(20),
            border: Border.all(color: Colors.amber.withOpacity(0.5), width: 1.5),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Align(
                alignment: Alignment.topRight,
                child: GestureDetector(
                  onTap: () => Navigator.pop(context),
                  child: const Icon(Icons.close, color: Colors.white54, size: 28),
                ),
              ),
              const Icon(Icons.movie_creation_rounded, color: Colors.amber, size: 60),
              const SizedBox(height: 15),
              const Text('اصنع محتواك السينمائي!', style: TextStyle(color: Colors.white, fontSize: 22, fontWeight: FontWeight.bold)),
              const SizedBox(height: 10),
              const Text('يمكنك الآن تسجيل قنواتك المفضلة بجودة عالية، وإضافة التعديلات، ونشرها على وسائل التواصل الاجتماعي.', textAlign: TextAlign.center, style: TextStyle(color: Colors.white70, fontSize: 14, height: 1.5)),
            ],
          ),
        ),
      ),
    );
  }
"""
            # إضافة الدالة قبل initState
            c = c.replace('  @override\n  void initState() {', ad_func + '\n  @override\n  void initState() {')
            # إضافة استدعاء الإعلان داخل initState الموجودة
            c = c.replace('super.initState();\n    _load();', 'super.initState();\n    _load();\n    Future.delayed(const Duration(milliseconds: 500), () { if (mounted) _showCinematicAd(); });')
            with open(rec_path, 'w', encoding='utf-8') as f: f.write(c)

    # 7. إضافة كود التحديث التلقائي في SplashScreen
    splash_path = os.path.join(app_dir, 'lib/features/splash/splash_screen.dart')
    if os.path.exists(splash_path):
        with open(splash_path, 'r', encoding='utf-8') as f: c = f.read()
        
        imports = "import 'package:github_release_apk_updater/github_release_apk_updater.dart';\nimport 'package:github_release_apk_updater/src/github_api_service.dart';\nimport 'package:github_release_apk_updater/src/apk_downloader_service.dart';\nimport 'package:github_release_apk_updater/src/version_comparator.dart';\n"
        if 'github_release_apk_updater' not in c:
            c = imports + c

        update_logic = """
  Future<void> _checkForUpdates() async {
    final updater = GithubReleaseApkUpdater();
    final apiService = GithubApiService();
    final downloader = ApkDownloaderService();
    final comparator = VersionComparator();

    try {
      final supportedAbis = await updater.getSupportedAbis();
      final release = await apiService.getLatestGithubAPKRelease(
        ownerGithub: 'mamdmarnar1-gif',
        repositoryGithub: 'sudani-iptv',
        apkKeyName: '', 
        supportedAbis: supportedAbis,
      );

      if (release != null) {
        final currentVersion = await updater.getCurrentAppVersion();
        final isNewer = comparator.isNewerVersion(release.version, currentVersion);

        if (isNewer && mounted) {
          showDialog(
            context: context,
            barrierDismissible: false,
            builder: (context) => AlertDialog(
              title: const Text('تحديث متوفر!'),
              content: Text('الإصدار الجديد ${release.version} متاح الآن. هل تريد التحديث؟'),
              actions: [
                TextButton(onPressed: () => Navigator.pop(context), child: const Text('لاحقاً')),
                ElevatedButton(
                  onPressed: () async {
                    Navigator.pop(context);
                    await downloader.downloadAndInstallApk(release, (received, total) {});
                  },
                  child: const Text('تحديث الآن'),
                ),
              ],
            ),
          );
        }
      }
    } catch (e) {
      print('Update check failed: $e');
    }
  }
"""
        if 'Future<void> _checkForUpdates()' not in c:
            if 'void initState()' in c:
                c = c.replace('super.initState();', 'super.initState();\n    _checkForUpdates();')
                # إضافة الدالة قبل آخر قوس
                last_brace_index = c.rfind('}')
                c = c[:last_brace_index] + update_logic + c[last_brace_index:]

        with open(splash_path, 'w', encoding='utf-8') as f: f.write(c)

    # 8. إضافة FileProvider إلى AndroidManifest.xml
    manifest_path = os.path.join(app_dir, 'overrides/AndroidManifest.xml')
    if os.path.exists(manifest_path):
        with open(manifest_path, 'r', encoding='utf-8') as f: c = f.read()
        if 'FileProvider' not in c:
            provider_xml = """
        <provider
            android:name="androidx.core.content.FileProvider"
            android:authorities="${applicationId}.fileprovider"
            android:exported="false"
            android:grantUriPermissions="true">
            <meta-data
                android:name="android.support.FILE_PROVIDER_PATHS"
                android:resource="@xml/file_paths" />
        </provider>
"""
            c = c.replace('</application>', provider_xml + '    </application>')
            with open(manifest_path, 'w', encoding='utf-8') as f: f.write(c)

    # 9. إنشاء ملف file_paths.xml
    xml_dir = os.path.join(app_dir, 'android/app/src/main/res/xml')
    os.makedirs(xml_dir, exist_ok=True)
    file_paths_content = """<?xml version="1.0" encoding="utf-8"?>
<paths>
    <external-path name="external_files" path="." />
    <cache-path name="cache" path="." />
    <files-path name="files" path="." />
    <external-files-path name="external_files" path="." />
</paths>
"""
    with open(os.path.join(xml_dir, 'file_paths.xml'), 'w', encoding='utf-8') as f:
        f.write(file_paths_content)

    # 10. إصلاح Gradle
    kts_path = os.path.join(app_dir, 'android/app/build.gradle.kts')
    groovy_path = os.path.join(app_dir, 'android/app/build.gradle')
    path = kts_path if os.path.exists(kts_path) else groovy_path
    is_kts = path == kts_path
    
    if os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as f: c = f.read()
        if 'coreLibraryDesugaring' not in c:
            if is_kts:
                c = c.replace('android {', 'android {\n    compileOptions {\n        isCoreLibraryDesugaringEnabled = true\n    }')
                c += '\ndependencies {\n    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.1.4")\n}\n'
            else:
                c = c.replace('android {', 'android {\n    compileOptions {\n        coreLibraryDesugaringEnabled true\n    }')
                c += "\ndependencies {\n    coreLibraryDesugaring 'com.android.tools:desugar_jdk_libs:2.1.4'\n}\n"
            with open(path, 'w', encoding='utf-8') as f: f.write(c)

if __name__ == '__main__':
    main()
