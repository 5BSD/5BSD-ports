--- data/skeletons/glr2.cc.orig
+++ data/skeletons/glr2.cc
@@ -1093,6 +1093,7 @@
       if (yylastDeleted == YY_NULLPTR || !yystates.empty ())
         return;
       yystates.push_back (yylastDeleted);
+      yylookaheadNeeds.push_back (false);
       YYCDEBUG << "Restoring last deleted stack as stack #0.\n";
       clearLastDeleted ();
     }
