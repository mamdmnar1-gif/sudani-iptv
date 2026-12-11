import os

def main():
    app_dir = 'app'
    if not os.path.exists(app_dir):
        print("Project directory not found!")
        return

    # 1. إضافة المكتبات
    pubspec_path = os.path.join(app_dir, 'pubspec.yaml')
    if os.path.exists(pubspec_path):
        with open(pubspec_path, 'r', encoding='utf-8') as f: c = f.read()
        if 'ffmpeg_kit_flutter_new' not in c:
            c = c.replace('dependencies:\n  flutter:\n    sdk: flutter', 'dependencies:\n  flutter:\n    sdk: flutter\n  ffmpeg_kit_flutter_new: ^4.6.3\n  github_release_apk_updater: ^1.0.12')
            with open(pubspec_path, 'w', encoding='utf-8') as f: f.write(c)

    # 1.5 إضافة صلاحية التثبيت
    manifest_path = os.path.join(app_dir, 'overrides/AndroidManifest.xml')
    if os.path.exists(manifest_path):
        with open(manifest_path, 'r', encoding='utf-8') as f: c = f.read()
        if 'REQUEST_INSTALL_PACKAGES' not in c:
            c = c.replace('</manifest>', '    <uses-permission android:name="android.permission.REQUEST_INSTALL_PACKAGES" />\n</manifest>')
            with open(manifest_path, 'w', encoding='utf-8') as f: f.write(c)

    # 2. إصلاح ملف main.dart (تشغيل Firebase في البداية)
    main_code = """import 'package:flutter/material.dart';
import 'package:firebase_core/firebase_core.dart';
import 'package:media_kit/media_kit.dart';
import 'package:flutter/services.dart';
import 'features/splash/splash_screen.dart';
import 'firebase_options.dart';
import 'core/theme_service.dart';
import 'core/locale_service.dart';
import 'core/background_recording_service.dart';
import 'core/notifications_service.dart';
import 'core/remote_config.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  SystemChrome.setPreferredOrientations([DeviceOrientation.portraitUp]);

  try {
    await Firebase.initializeApp(options: firebaseOptions);
  } catch (_) {}

  try {
    await RemoteConfigService.instance.init(); // <-- إصلاح: تشغيل جلب البيانات
  } catch (_) {}

  try {
    await ThemeService.instance.load();
  } catch (_) {}

  try {
    await LocaleService.instance.load();
  } catch (_) {}

  try {
    MediaKit.ensureInitialized();
  } catch (_) {}

  try {
    await NotificationsService.instance.init();
  } catch (_) {}

  try {
    await BackgroundRecordingService.instance.ensureConfigured();
  } catch (_) {}

  runApp(const ShahidPlusApp());
}

class ShahidPlusApp extends StatefulWidget {
  const ShahidPlusApp({super.key});

  @override
  State<ShahidPlusApp> createState() => _ShahidPlusAppState();
}

class _ShahidPlusAppState extends State<ShahidPlusApp> {
  @override
  void initState() {
    super.initState();
    ThemeService.instance.addListener(_rebuild);
    LocaleService.instance.addListener(_rebuild);
  }

  void _rebuild() {
    if (mounted) setState(() {});
  }

  @override
  void dispose() {
    ThemeService.instance.removeListener(_rebuild);
    LocaleService.instance.removeListener(_rebuild);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Directionality(
      textDirection: LocaleService.instance.direction,
      child: MaterialApp(
        title: 'شاهد+',
        debugShowCheckedModeBanner: false,
        locale: LocaleService.instance.locale,
        theme: ThemeService.instance.buildTheme(),
        home: const SplashScreen(),
      ),
    );
  }
}
"""
    with open(os.path.join(app_dir, 'lib/main.dart'), 'w', encoding='utf-8') as f: f.write(main_code)

    # 3. إنشاء RecordingManager
    manager_code = """import 'package:flutter/foundation.dart';
import 'background_recording_service.dart';

class RecordingManager extends ChangeNotifier {
  RecordingManager._();
  static final RecordingManager instance = RecordingManager._();

  bool _isRecording = false;
  String? _recordingChannelId;
  Duration _elapsed = Duration.zero;

  bool get isRecording => _isRecording;
  String? get recordingChannelId => _recordingChannelId;
  Duration get elapsed => _elapsed;

  void updateFromService() {
    final service = BackgroundRecordingService.instance;
    _isRecording = service.isRecording;
    _recordingChannelId = service.recordingChannelId;
    _elapsed = service.recordingElapsed;
    notifyListeners();
  }
}
"""
    with open(os.path.join(app_dir, 'lib/core/recording_manager.dart'), 'w', encoding='utf-8') as f: f.write(manager_code)

    # 4. إنشاء FFmpegRecorder
    ffmpeg_code = """import 'dart:async';
import 'dart:io';
import 'package:ffmpeg_kit_flutter_new/ffmpeg_kit.dart';
import 'package:ffmpeg_kit_flutter_new/return_code.dart';
import 'package:ffmpeg_kit_flutter_new/ffmpeg_session.dart';

class FFmpegRecorder {
  final String playlistUrl;
  final String outputPath;
  FFmpegSession? _session;
  DateTime? _startedAt;
  bool _stopped = false;
  bool _fullyStopped = false;

  FFmpegRecorder({required this.playlistUrl, required this.outputPath});

  Duration get elapsed => _startedAt == null ? Duration.zero : DateTime.now().difference(_startedAt!);
  bool get isFullyStopped => _fullyStopped;
  void stop() {
    _stopped = true;
    _session?.cancel();
  }

  Future<void> run() async {
    _startedAt = DateTime.now();
    await File(outputPath).parent.create(recursive: true);
    final ua = 'Mozilla/5.0 (Linux; Android 13; Mobile) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36';
    final origin = Uri.parse(playlistUrl).origin;
    final headers = 'Referer: $origin/\\r\\nOrigin: $origin\\r\\n';
    final command = '-y -user_agent "$ua" -headers "$headers" -i "$playlistUrl" -c copy "$outputPath"';
    _session = await FFmpegKit.executeAsync(command, (session) async {
      final returnCode = await session.getReturnCode();
      _fullyStopped = true;
    });
    while (!_stopped) { await Future.delayed(const Duration(seconds: 1)); }
  }
}
"""
    with open(os.path.join(app_dir, 'lib/core/ffmpeg_recorder.dart'), 'w', encoding='utf-8') as f: f.write(ffmpeg_code)

    # 5. كتابة BackgroundRecordingService بالكامل
    bg_service_code = """import 'dart:async';
import 'dart:io';
import 'package:shared_preferences/shared_preferences.dart';
import 'ffmpeg_recorder.dart';
import 'recordings_service.dart';
import 'auto_alerts_checker.dart';
import 'recording_manager.dart';

const kLastRecordingFailureKey = 'last_recording_failure_v1';

class BackgroundRecordingService {
  BackgroundRecordingService._();
  static final BackgroundRecordingService instance = BackgroundRecordingService._();

  FFmpegRecorder? _current;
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
    _alertsTimer ??= Timer.periodic(const Duration(minutes: 5), (_) { runAutoAlertsCheck().catchError((_) {}); });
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

    final recorder = FFmpegRecorder(playlistUrl: playlistUrl, outputPath: outputPath);
    _current = recorder;
    recorder.run().catchError((_) => _finishRecording());

    _ticker?.cancel();
    _ticker = Timer.periodic(const Duration(seconds: 1), (_) {
      try {
        final elapsed = _current?.elapsed ?? Duration.zero;
        RecordingManager.instance.updateFromService();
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
      for (int i = 0; i < 50 && !rec.isFullyStopped; i++) { await Future.delayed(const Duration(milliseconds: 200)); }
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
              await prefs.setString(kLastRecordingFailureKey, 'لم نتمكن من تسجيل محتوى حقيقي.');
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
      RecordingManager.instance.updateFromService();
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

    # 6. شاشة البداية الاحترافية (بيضاء بالكامل)
    splash_code = """import 'dart:async';
import 'dart:math';
import 'package:flutter/material.dart';
import '../channels/channels_screen.dart';
import 'package:github_release_apk_updater/github_release_apk_updater.dart';
import 'package:github_release_apk_updater/src/github_api_service.dart';
import 'package:github_release_apk_updater/src/apk_downloader_service.dart';
import 'package:github_release_apk_updater/src/version_comparator.dart';

class SplashScreen extends StatefulWidget {
  const SplashScreen({super.key});
  @override
  State<SplashScreen> createState() => _SplashScreenState();
}

class _SplashScreenState extends State<SplashScreen> with SingleTickerProviderStateMixin {
  late AnimationController _controller;

  @override
  void initState() {
    super.initState();
    _controller = AnimationController(
      vsync: this, 
      duration: const Duration(milliseconds: 1200)
    )..repeat();

    Timer(const Duration(seconds: 3), () {
      if (mounted) {
        Navigator.of(context).pushReplacement(PageRouteBuilder(
          pageBuilder: (_, __, ___) => const ChannelsScreen(),
          transitionsBuilder: (_, animation, __, child) => FadeTransition(opacity: animation, child: child),
          transitionDuration: const Duration(milliseconds: 600),
        ));
      }
    });
    _checkForUpdates();
  }

  Future<void> _checkForUpdates() async {
    final updater = GithubReleaseApkUpdater();
    final apiService = GithubApiService();
    final downloader = ApkDownloaderService();
    final comparator = VersionComparator();
    try {
      final supportedAbis = await updater.getSupportedAbis();
      final release = await apiService.getLatestGithubAPKRelease(ownerGithub: 'mamdmarnar1-gif', repositoryGithub: 'sudani-iptv', apkKeyName: '', supportedAbis: supportedAbis);
      if (release != null) {
        final currentVersion = await updater.getCurrentAppVersion();
        if (comparator.isNewerVersion(release.version, currentVersion) && mounted) {
          showDialog(
            context: context, barrierDismissible: false,
            builder: (context) => AlertDialog(
              title: const Text('تحديث متوفر!'),
              content: Text('الإصدار الجديد ${release.version} متاح الآن. هل تريد التحديث؟'),
              actions: [
                TextButton(onPressed: () => Navigator.pop(context), child: const Text('لاحقاً')),
                ElevatedButton(
                  onPressed: () async {
                    Navigator.pop(context);
                    final filePath = await downloader.downloadAPK(release.apkUrl, null, (received, total) {});
                    if (filePath != null) await updater.installApk(filePath);
                  },
                  child: const Text('تحديث الآن'),
                ),
              ],
            ),
          );
        }
      }
    } catch (e) { print('Update check failed: $e'); }
  }

  @override
  void dispose() { _controller.dispose(); super.dispose(); }

  Widget _buildDot(int index, Color color) {
    return AnimatedBuilder(
      animation: _controller,
      builder: (context, child) {
        final delay = index * 0.15;
        final t = (_controller.value - delay) % 1.0;
        final bounce = sin(t * pi) * 12; 
        final rotation = _controller.value * 2 * pi;
        
        return Transform.translate(
          offset: Offset(0, -bounce),
          child: Transform.rotate(
            angle: rotation,
            child: Container(
              width: 13,
              height: 13,
              margin: const EdgeInsets.symmetric(horizontal: 2),
              decoration: BoxDecoration(
                color: color,
                shape: BoxShape.circle,
                boxShadow: [
                  BoxShadow(color: color.withOpacity(0.4), blurRadius: 8, offset: const Offset(0, 4))
                ]
              ),
            ),
          ),
        );
      }
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: Colors.white, // خلفية بيضاء نقية
      body: Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            // الشعار
            SizedBox(
              width: 280,
              height: 120,
              child: Stack(
                alignment: Alignment.center,
                children: [
                  // النص الأساسي
                  Row(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.baseline,
                    textBaseline: TextBaseline.alphabetic,
                    children: [
                      Text(
                        'شاهد',
                        style: TextStyle(
                          fontSize: 75,
                          fontWeight: FontWeight.w900,
                          color: const Color(0xFF111111),
                          fontFamily: 'Roboto',
                          letterSpacing: -2,
                        ),
                      ),
                      Text(
                        '+',
                        style: TextStyle(
                          fontSize: 75,
                          fontWeight: FontWeight.w900,
                          color: const Color(0xFF111111),
                        ),
                      ),
                    ],
                  ),
                  
                  // قناع أبيض لإخفاء النقاط الأصلية
                  Positioned(
                    top: 0, 
                    right: 85, 
                    child: Container(
                      width: 70,
                      height: 35,
                      color: Colors.white, 
                    ),
                  ),
                  
                  // النقاط المتحركة
                  Positioned(
                    top: 2, 
                    right: 88, 
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        _buildDot(0, const Color(0xFF00E676)),
                        _buildDot(1, const Color(0xFF00E676)),
                        _buildDot(2, const Color(0xFF00A8FF)),
                      ],
                    ),
                  ),

                  // كلمة TV
                  Positioned(
                    top: -15,
                    right: 30,
                    child: Text(
                      'TV',
                      style: TextStyle(
                        fontSize: 18,
                        fontWeight: FontWeight.w900,
                        color: const Color(0xFF1A73E8),
                        fontStyle: FontStyle.italic,
                      ),
                    ),
                  ),
                ],
              ),
            ),
            const SizedBox(height: 60),
            // مؤشر تحميل بسيط
            const SizedBox(
              width: 24,
              height: 24,
              child: CircularProgressIndicator(
                strokeWidth: 2.5,
                valueColor: AlwaysStoppedAnimation<Color>(Color(0xFF1A73E8)),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
"""
    with open(os.path.join(app_dir, 'lib/features/splash/splash_screen.dart'), 'w', encoding='utf-8') as f: f.write(splash_code)

    # 7. مشغل الفيديو (العلامة المائية + الدوران)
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
import '../../core/recording_manager.dart';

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
    SystemChrome.setPreferredOrientations([DeviceOrientation.portraitUp, DeviceOrientation.landscapeLeft, DeviceOrientation.landscapeRight]);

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

    RecordingManager.instance.addListener(_onRecordingUpdate);
    _onRecordingUpdate();
    _startHideTimer();
  }

  void _onRecordingUpdate() {
    if (mounted) {
      setState(() {
        _isRecording = RecordingManager.instance.isRecording && RecordingManager.instance.recordingChannelId == widget.channel.id;
        if (_isRecording) _recordingElapsed = RecordingManager.instance.elapsed;
      });
    }
  }

  void _startHideTimer() {
    _hideControlsTimer?.cancel();
    _hideControlsTimer = Timer(const Duration(seconds: 4), () { if (mounted && _isPlaying) setState(() => _showControls = false); });
  }

  void _toggleControls() {
    setState(() => _showControls = !_showControls);
    if (_showControls) _startHideTimer();
  }

  Future<void> _toggleRecording() async {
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
          channelId: widget.channel.id, channelName: widget.channel.name,
          playlistUrl: widget.channel.streamUrl, outputPath: outputPath, maxDurationSeconds: chosen,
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
    RecordingManager.instance.removeListener(_onRecordingUpdate);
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
            
            // العلامة المائية
            Positioned(
              top: 50, left: 20,
              child: Opacity(
                opacity: 0.4,
                child: Row(
                  children: [
                    const Icon(Icons.play_circle_fill, color: Colors.white, size: 20),
                    const SizedBox(width: 5),
                    const Text('شاهد+', style: TextStyle(color: Colors.white, fontWeight: FontWeight.bold, fontSize: 16)),
                  ],
                ),
              ),
            ),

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
                          data: SliderTheme.of(context).copyWith(trackHeight: 3, thumbShape: const RoundSliderThumbShape(enabledThumbRadius: 6), overlayShape: const RoundSliderOverlayShape(overlayRadius: 14)),
                          child: Slider(
                            value: _position.inSeconds.toDouble(), min: 0, max: _duration.inSeconds.toDouble() > 0 ? _duration.inSeconds.toDouble() : 1,
                            onChanged: (val) => _player.seek(Duration(seconds: val.toInt())), activeColor: Colors.amber, inactiveColor: Colors.white30,
                          ),
                        ),
                        Row(
                          mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                          children: [
                            IconButton(icon: const Icon(Icons.volume_up, color: Colors.white), onPressed: () {}),
                            IconButton(iconSize: 50, icon: Icon(_isPlaying ? Icons.pause_circle_filled : Icons.play_circle_filled, color: Colors.white), onPressed: () => _player.playOrPause()),
                            IconButton(icon: Icon(_isRecording ? Icons.stop_circle : Icons.fiber_manual_record, color: _isRecording ? Colors.red : Colors.white, size: 30), onPressed: _toggleRecording),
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

    # 8. إصلاح Gradle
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
