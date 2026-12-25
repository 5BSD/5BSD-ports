--- t/porting/dual-life.t.orig
+++ t/porting/dual-life.t
@@ -52,5 +52,6 @@ find(
   { no_chdir => 1, wanted => sub {
     my $name = $File::Find::name;
     return if $name =~ /blib/;
+    return if $name =~ /\.orig\z/;
     return unless $name =~ m{/(?:bin|scripts?)/\S+\z} && $name !~ m{/t/};
     $name =~ s/${ext}\z//;
